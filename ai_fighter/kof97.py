"""KOF97 @ NeoGeoLauncher：从吸引画面一路进到实际对战，再用屏幕血条读数做简易 AI 操控。

整条链路都实测过（AES 家用模式，`neogeo-launcher.exe roms/kof97.zip --aes --scale 2`）：
    启动 ~6.5s → CHARACTERS RANKING（吸引排名画面）
    START      → MODE SELECT 菜单（TEAM PLAY 高亮）
    A          → HOW TO PLAY 教学页
    A          → 选人画面（3×3 队伍格，TIME 20）
    A          → 选 ADVANCED/EXTRA（默认高亮 ADVANCED）
    A          → MEMBER SELECT（确认出场队员）
    A × 4      → 依次确认队员 → ORDER SELECT（倒计时 6s，自动排好）
    再等 ~10s  → VS 画面 → 对战开始（P1 = KYO，对手 = CPU）

白盒观测（F5 存档 → NGLSTATE 解压 → 68K 工作 RAM，见 ai_fighter/nglstate.py）：
    `save_state()` 发 F5 等存档写出并解析成 `NGLState`，`observe()` 直接返回
    {p1_hp, p2_hp, p1_hp_pct, p2_hp_pct, p1_x, p1_y, p2_x, p2_y, p1_screen_x,
     p2_screen_x, camera_x, timer, frame_in_sec}，不用截图也能读血量/坐标/计时；
    `load_state()` 发 F8 读档 = 悔棋回到上次存档时刻。
截图血条仍保留作对照：顶部 y≈72 一行纯橙色像素 (255,149,4)，P1 x∈[70,300]，P2 x∈[355,580]，
满血 208px（实测开机首帧 P1=208 / P2=208），换算 = RAM 血量/103 × 208。
"""
from __future__ import annotations

import time
from pathlib import Path

from PIL import Image

from ai_fighter.ngl import NeoGeoLauncherEnv, ROOT, LAUNCHER_DIR
from ai_fighter.nglstate import NGLState, format_obs

OUT_DIR = ROOT / "out" / "kof97_run"

# NeoGeoLauncher 的存档目录：user/data/neogeo-launcher/states/<game hash>/*.state
STATES_DIR = LAUNCHER_DIR / "user" / "data" / "neogeo-launcher" / "states"

# 血条几何（656×519 窗口坐标，--scale 2）
HP_ROW = 72
P1_X = (70, 300)
P2_X = (355, 580)
HP_COLOR = (255, 149, 4)
HP_FULL_PX = 208  # 满血亮像素长度（校准值，见 calibrate_hp）

# 简易 AI 可用的按键（默认键位）
DIRS = ("LEFT", "RIGHT", "UP", "DOWN")
BUTTONS = ("A", "B", "C", "D")


class KOF97Env:
    """在 NeoGeoLauncher 窗口上封装 KOF97 的启动/进对战/观测/操作。"""

    def __init__(self, out_dir: str | Path | None = None) -> None:
        self.env = NeoGeoLauncherEnv()
        self.out_dir = Path(out_dir) if out_dir else OUT_DIR
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.shots: list[str] = []

    # ---------- 截图 ----------
    def shot(self, name: str) -> Image.Image:
        img = self.env.shot(self.out_dir / name)
        self.shots.append(name)
        return img

    def refresh(self) -> None:
        """重新绑定当前 Neo Geo Launcher 窗口（重启后 hwnd 会变）。"""
        self.env = NeoGeoLauncherEnv()

    # ---------- 启动到对战 ----------
    def boot_to_match(self, fresh: bool = True, wait_first: float = 6.5,
                      shot: bool = True) -> None:
        """(重新)启动 KOF97 并走完菜单进入对战。"""
        if fresh:
            self.restart()
            time.sleep(wait_first)
            self.refresh()
            if shot:
                self.shot("00_boot.png")
        # 固定菜单流程（实测）：START → A → A → A → A
        self.env.press("START", hold=0.12, wait=1.2)
        if shot:
            self.shot("01_mode_select.png")
        self.env.press("A", hold=0.12, wait=1.2)   # 选中 TEAM PLAY → HOW TO PLAY
        if shot:
            self.shot("02_how_to_play.png")
        self.env.press("A", hold=0.12, wait=1.2)   # → 选人画面（3×3 队伍格）
        if shot:
            self.shot("03_team_select.png")
        self.env.press("A", hold=0.12, wait=1.2)   # 确认队伍 → 选 ADVANCED/EXTRA 模式
        if shot:
            self.shot("04_adv_select.png")
        self.env.press("A", hold=0.12, wait=1.2)   # 选 ADVANCED → MEMBER SELECT
        if shot:
            self.shot("05_member_select.png")
        for _ in range(4):
            self.env.press("A", hold=0.1, wait=0.7)   # 依次确认出场队员
        if shot:
            self.shot("06_order_select.png")
        # 等对战真正开始：ORDER SELECT 倒计时 6s + 转场 + VS 画面，直到血条亮起（双方 > 90%）
        deadline = time.time() + 35
        while time.time() < deadline:
            p1, p2 = self.hp_pct()
            if p1 > 0.9 and p2 > 0.9:
                break
            time.sleep(0.5)
        time.sleep(0.2)
        if shot:
            self.shot("07_match_start.png")

    @staticmethod
    def restart(*extra_args: str) -> int:
        """结束旧进程，以 AES 家用模式重新启动 kof97.zip，返回新 pid。"""
        import subprocess

        subprocess.run(["taskkill", "/F", "/IM", "neogeo-launcher.exe"],
                       capture_output=True, text=True)
        time.sleep(1.0)
        rom = ROOT / "roms" / "kof97.zip"
        if not rom.exists():
            rom = ROOT / "kof97.zip"
        args = ["--aes", "--scale", "2", *extra_args]
        proc = NeoGeoLauncherEnv.launch(rom, *args, wait=0.0)
        return proc.pid

    # ---------- 观测：血条 ----------
    @staticmethod
    def hp_pixels(img: Image.Image) -> tuple[int, int]:
        """返回 (P1, P2) 血条亮橙色像素长度（px）。"""
        px = img.convert("RGB").load()

        def run_len(x0: int, x1: int) -> int:
            n = 0
            for x in range(x0, x1):
                r, g, b = px[x, HP_ROW]
                if abs(r - HP_COLOR[0]) < 24 and abs(g - HP_COLOR[1]) < 24 and b < 60:
                    n += 1
            return n

        return run_len(*P1_X), run_len(*P2_X)

    def hp_pct(self, img: Image.Image | None = None) -> tuple[float, float]:
        """(P1%, P2%)，按满血长度归一化，截断到 0..1。"""
        if img is None:
            img = self.env.screenshot()
        p1, p2 = self.hp_pixels(img)
        f = float(HP_FULL_PX)
        return min(1.0, p1 / f), min(1.0, p2 / f)

    # ---------- 白盒观测：F5 存档 → NGLSTATE → 68K 工作 RAM ----------
    @staticmethod
    def state_dir() -> Path:
        """存档目录：states/<hash>/（kof97 hash = a074c03d）。"""
        dirs = [p for p in STATES_DIR.glob("*") if p.is_dir()]
        if not dirs:
            raise FileNotFoundError(f"没找到 NGLSTATE 存档目录：{STATES_DIR}")
        return dirs[0]

    def save_state(self, timeout: float = 2.5, retries: int = 3) -> NGLState:
        """发 F5 存到当前槽，等 .state 写完后解析成 NGLState（含 64KB 68K 工作 RAM）。

        偶尔会有一次 F5 没被游戏接住（实测连续采样时约 1/20 概率），所以超时就重发一次。
        """
        sdir = self.state_dir()
        for attempt in range(retries):
            before = {p.name: p.stat().st_mtime_ns for p in sdir.glob("*.state")}
            self.env.press("F5", hold=0.06, wait=0.0)
            deadline = time.time() + timeout
            while time.time() < deadline:
                for p in sdir.glob("*.state"):
                    try:
                        if before.get(p.name) == p.stat().st_mtime_ns:
                            continue
                        return NGLState.from_file(p)  # 文件可能还在写，解析失败就重试
                    except Exception:
                        continue
                time.sleep(0.02)
        raise TimeoutError("F5 后没等到新的 .state 文件")

    def load_state(self, wait: float = 1.0) -> None:
        """发 F8 读取当前槽（悔棋，回到上次 save_state 的时刻）。"""
        self.env.press("F8", hold=0.06, wait=wait)

    def observe(self) -> dict:
        """RAM 观测（不用截图）：血量 / 坐标 / 镜头 / 计时。"""
        return self.save_state().kof97()

    def observe_str(self) -> str:
        return format_obs(self.observe())

    # ---------- 动作 ----------
    def hold_dir(self, direction: str, seconds: float) -> None:
        if direction:
            self.env.hold([direction], seconds)
        else:
            time.sleep(seconds)

    def tap(self, key: str, hold: float = 0.08, wait: float = 0.06) -> None:
        self.env.press(key, hold=hold, wait=wait)

    # ---------- 白盒 AI：RAM 观测（血量/坐标/计时）闭环 ----------
    @staticmethod
    def round_state(o: dict) -> str:
        """由 RAM 观测判定回合状态：fighting / ko / timeover。

        KO 时被扣过量的一方血量会下溢（实测 P2：5 → 65531=0xFFFB），所以 > 103 也算 KO。
        """
        hp = o["hp_max"]
        if o["p1_hp"] <= 0 or o["p1_hp"] > hp or o["p2_hp"] <= 0 or o["p2_hp"] > hp:
            return "ko"
        if o["timer"] is not None and o["timer"] <= 0:
            return "timeover"
        return "fighting"

    def ram_ai(self, seconds: float = 60.0, report_every: float = 1.2) -> dict:
        """距控 AI：每一步都读 RAM（血量/坐标/计时）再出招，打到分出胜负或超时。

        策略（纯反馈，不靠截图）：
          - dx > 75       ：按 P2−P1 的符号选 LEFT/RIGHT 走过去
          - 46 < dx ≤ 75  ：D 重腿（判定长）
          - dx ≤ 46       ：A → A → D 连段
          - 血量掉了（挨打）：先朝反方向拉后防 0.3s，再反击
          - 自己空中：等落地；对手跳过来（dx≤95）：拉后防 0.35s，远了就继续走近
          - 回合结束（KO / 计时到 0）：记一笔，轮询等下一回合（败方换人满血 + 计时重置回 60s）；
            45 秒内等不到新回合就判定整场比赛结束。
        返回 {"log": [...每次采样...], "rounds": [...回合结果...]}。
        """
        t0 = time.time()
        log: list[dict] = []
        rounds: list[dict] = []
        last_log = 0.0
        prev_p1_hp: int | None = None
        while time.time() - t0 < seconds and len(rounds) < 8:
            try:
                o = self.observe()
            except TimeoutError:
                continue
            now = time.time() - t0
            rs = self.round_state(o)
            if rs != "fighting":
                winner = "P1" if (o["p2_hp"] <= 0 or o["p2_hp"] > o["hp_max"]) else "P2"
                rounds.append({"t": round(now, 1), "why": rs, "winner": winner,
                               "p1_hp": o["p1_hp"], "p2_hp": o["p2_hp"]})
                print(f"  [ram] t={now:4.1f}s  ★ 回合结束（{rs}） P1={o['p1_hp']} P2={o['p2_hp']} → {winner} 赢")
                try:  # 落一张 WINNER 画面当证据（KO 后约 17s 定格，够拍）
                    time.sleep(0.5)
                    self.shot(f"ram_ko{len(rounds)}_{winner}.png")
                except Exception:
                    pass
                t_wait = time.time()
                o2 = None
                # KO 后实测：计时先定格（WINNER 画面 ~17s），再快速归 0，然后重置回 60s 并换人满血
                while time.time() - t_wait < 45.0:
                    time.sleep(0.6)
                    try:
                        o2 = self.observe()
                    except TimeoutError:
                        o2 = None
                        continue
                    # 新回合开始的标志：败方换人后血量回到 0..103，且计时重置回 60s
                    if self.round_state(o2) == "fighting" and (o2["timer"] or 0) >= 55:
                        break
                    o2 = None
                if o2 is None:
                    print("  [ram] 45 秒内没等到新回合（计时未重置回 60s）→ 判定整场比赛结束")
                    break
                print(f"  [ram] 新回合开始: HP P1={o2['p1_hp']} P2={o2['p2_hp']} 计时={o2['timer']}s")
                prev_p1_hp = None
                continue

            dx = o["p2_x"] - o["p1_x"]
            adx = abs(dx)
            toward = "RIGHT" if dx > 0 else "LEFT"
            away = "LEFT" if dx > 0 else "RIGHT"
            hit = prev_p1_hp is not None and o["p1_hp"] < prev_p1_hp
            prev_p1_hp = o["p1_hp"]

            if o["p1_y"] != 216:
                act = "自己空中，等落地"
                time.sleep(0.10)
            elif o["p2_y"] != 216:
                if adx <= 95:  # 对手跳过来：拉后架防，别站着挨跳踢
                    act = f"对手跳攻→{away} 防 0.35s"
                    self.hold_dir(away, 0.35)
                else:
                    act = f"对手跳起，走近 {toward}"
                    self.hold_dir(toward, 0.18)
            elif hit:
                act = f"挨打→{away} 防 0.3s"
                self.hold_dir(away, 0.30)
            elif adx > 75:
                act = f"走近 {toward}"
                self.hold_dir(toward, 0.18)
            elif adx > 46:
                act = "重腿 D"
                self.tap("D", hold=0.05, wait=0.03)
            else:
                act = "连段 A-A-D"
                self.tap("A", hold=0.05, wait=0.02)
                self.tap("A", hold=0.05, wait=0.02)
                self.tap("D", hold=0.05, wait=0.04)

            if now - last_log >= report_every:
                last_log = now
                log.append({"t": round(now, 1), "p1_hp": o["p1_hp"], "p2_hp": o["p2_hp"],
                            "dx": adx, "timer": o["timer"], "act": act})
                print(f"  [ram] t={now:4.1f}s  HP {o['p1_hp']:3d}/{o['p2_hp']:3d}  dx={adx:3d}"
                      f"  t={o['timer']}s → {act}")
        return {"log": log, "rounds": rounds}

    # ---------- 简易 AI ----------
    def rush_ai(self, seconds: float = 12.0, report_every: float = 1.0) -> list[dict]:
        """莽夫 AI：向右推进贴近对手 → A 轻拳连打，每 3 拳接一发 D 重腿。

        没有内存读位置，靠「按时间推进 + 血条反馈」构成闭环：
        每轮读一次血条，若对手血量下降说明打中了，保持连打；若一直打不到就继续往右压。
        返回每轮的血量日志。
        """
        t0 = time.time()
        log: list[dict] = []
        last_p2 = 1.0
        last_log = 0.0
        step = 0
        while time.time() - t0 < seconds:
            p1, p2 = self.hp_pct()
            if p2 < last_p2 - 0.005:  # 对手掉血了 → 贴身连打
                last_p2 = p2
                self.tap("A", hold=0.06, wait=0.02)
                self.tap("A", hold=0.06, wait=0.02)
                self.tap("D", hold=0.06, wait=0.05)
            else:
                step += 1
                if step % 3 == 0:       # 每三轮压进一小步，避免一直往角落顶
                    self.hold_dir("RIGHT", 0.28)
                    self.tap("A", hold=0.06, wait=0.04)
                else:
                    self.hold_dir("RIGHT", 0.12)
                    self.tap("A", hold=0.06, wait=0.04)
            now = time.time() - t0
            if now - last_log >= report_every:
                last_log = now
                entry = {"t": round(now, 1), "p1": round(p1, 3), "p2": round(p2, 3)}
                log.append(entry)
                print("  [rush] t=%4.1fs  P1=%3d%%  P2=%3d%%" % (now, p1 * 100, p2 * 100))
        return log