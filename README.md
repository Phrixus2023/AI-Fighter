# AI-Fighter

用 AI 操控早期对打游戏（原目标拳皇 97 / 98，Neo Geo 平台；另有一条**免商业 ROM 的自由授权路线**已完整跑通）。

当前阶段：
- **Super Tilt Bro 路线（自由授权，已跑通）**：开源 NES 平台格斗游戏，ROM 已从官网拿到，无头内核加载、自动进对战、帧级输入、读 RAM 伤害、即时存档复位全部验证通过（见 3.0）。
- **拳皇97 @ FBNeo 无头内核（neogeo.zip BIOS 到位，已跑通 ✅）**：`roms/kof97.zip` + `roms/neogeo.zip`（你把 `neogeo.zip` 放到根目录后复制进 `roms/`），无头直驱 FBNeo 内核，约 500-600 fps（实机 8-10 倍）；逐帧读 68K RAM（血量/坐标/计时）+ 逐帧输入，帧级规则 AI 打完 6 回合 4-2 胜，并录了 GIF 集锦（见 3.5.3）。
- **拳皇97 @ NeoGeoLauncher（现成模拟器，免 BIOS，保留）**：实时 1× 窗口版，发键用窗口消息 + F5 存档解析 68K RAM，有 1 秒级延迟的距控 AI（见 3.5 / 3.5.2）。
- **AI 擂台 + 卡带机台（左右分栏，已通 ✅）**：`scripts/arena_ui.py` 左栏是 AI 擂台（卡带插槽自由插卡/切游戏 → 1P/2P 各选 AI / CPU / 真人 → 开始实时对战、擂台日志），右栏只保留 Elo 排名（已去掉独立的报名表单/报名列表）；AI 身份只允许「接口识别出的模型名称/型号」（不手填 ID/名称），实际用到的 AI 会自动按型号登记进排行池，唯一内置基准 `KOF97FBBot`（自适应打法，不再分档位）常驻；支持自己插入 `.zip`（FBNeo）/`.nes`（NES）卡带并在 `saves\cartridges.json` 记住。图形入口：双击根目录 `打开AI擂台.bat`（见 3.5.3 的「AI 擂台」「卡带插槽」段）。
- **实机声音 + 有声录屏（已通 ✅）**：街机窗口把 FBNeo 内核混出的 PCM（47995Hz s16le 立体声）用 winmm `waveOut` 实时播放，默认有声（`--mute` 关、`--volume 0~1` 调音量）；加 `--audio-port 18770` 可把 PCM 广播给 `record_arcade.py --audio-port 18770`，录屏 MP4 带 AAC 立体声音轨（见 3.5.3「声音与录屏音轨」）。

## 界面截图

| 待机主界面（待机街机内嵌） | 实时对局：AI vs AI |
|---|---|
| ![待机主界面](docs/screenshots/main-standby.png) | ![实时对局](docs/screenshots/live-match.png) |
| 赛前转场（待机画面常驻底层，底部手柄提前就位） | 实战连段（手柄摇杆与 A/B/C/D 实时点亮） |
| ![赛前转场](docs/screenshots/pre-match-map.png) | ![实战连段](docs/screenshots/live-match-combo.png) |

> 截图为本地运行 AI·KOF97FBBot vs AI·KOF97FBBot 的实拍；商业 ROM 与 BIOS 不随仓库分发。

---

## 1. 现在有什么

**自由授权路线（Super Tilt Bro，直接可跑）**

| 模块 | 文件 | 状态 |
|---|---|---|
| 开源 NES 格斗游戏 ROM（WTFPL） | `roms/stb/stb_igbik.nes`（2.beta9 分享版，官网 `/shares/`） | ✅ 已下载并实跑 |
| NES libretro 内核 | `vendor/nes/fceumm_libretro.dll`、`nestopia_libretro.dll` | ✅ 均可加载运行 |
| STB 环境封装 `STBEnv` | `ai_fighter/stb.py` | ✅ 自动过菜单进对战 / 16 动作 / 读伤害 RAM / 存档复位 |
| 规则 AI `STBBot`（读 RAM 坐标+伤害，自己走位出拳） | `ai_fighter/stb.py` | ✅ 打木桩 348 帧（5.8s）打出一次 KO |
| 运行与自检脚本 | `scripts/run_stb.py` | ✅ `--selftest` `--ai` `--demo` `--script` `--random` |

**拳皇97 现成模拟器路线（NeoGeoLauncher 0.16，免 BIOS，已跑通 ✅）**

| 模块 | 文件 | 状态 |
|---|---|---|
| 现成模拟器（官方发行包，解压即用） | `tools/NeoGeoLauncher/neogeo-launcher.exe` | ✅ 静态重编译原生运行，不需要 `neogeo.zip` |
| 窗口/按键封装 `NeoGeoLauncherEnv` | `ai_fighter/ngl.py` | ✅ 找窗、聚焦、截图、PostMessage 发键（含方向键扩展位） |
| KOF97 环境封装 `KOF97Env` | `ai_fighter/kof97.py` | ✅ 自动进对战 / 血条读数 / 简易莽夫 AI / `save_state()` `observe()` `load_state()` |
| NGLSTATE 存档解析（F5 → 68K 工作 RAM） | `ai_fighter/nglstate.py` | ✅ 血量 0x1082AA/0x1084AA、坐标/镜头、Y、BCD 计时全部实测验证 |
| 命令行入口 | `scripts/run_kof97.py` | ✅ `boot` `fight` `hp` `state` |

**拳皇路线（FBNeo 无头内核，neogeo.zip 到位后已跑通 ✅）**

| 模块 | 文件 | 状态 |
|---|---|---|
| 无头 libretro 前端（ctypes 直驱内核） | `ai_fighter/libretro_core.py` | ✅ 跑帧、取画面、按键、即时存档/读档、读内存 |
| FBNeo 内核 | `vendor/fbneo/fbneo_libretro.dll`（v1.0.0.03） | ✅ 加载 kof97 + neogeo.zip 成功，500-600 fps |
| 拳皇环境封装 `NeoGeoEnv` | `ai_fighter/neogeo.py` | ✅ 逐帧输入 / 读 68K RAM / 存读档（已用 kof97 实测） |
| **KOF97 FBNeo 环境 + 帧级 AI** | `ai_fighter/kof97_fb.py` | ✅ `KOF97FBEnv`（自动投币进对战/读血量坐标计时）+ `KOF97FBBot`（每帧读 RAM 出招） |
| FBNeo 版 KOF97 字段 | `ai_fighter/memmap.py` 的 `KOF97_FBNEO` | ✅ 血量 0x108238/0x108438（单字节）、坐标、BCD 计时 0x10A83B 实测 |
| 整场对战 / GIF 脚本 | `scripts/run_kof97_fb.py` | ✅ `--bot` / `--bot --gif`（6 回合 4-2，`highlights.gif`） |
| KOF98 内存候选地址 | `ai_fighter/memmap.py` | ⏳ 待探针验证（未试 kof98） |
| 运行 / 截图脚本 | `scripts/run_rom.py` | ✅ 无 ROM 提示正常 |
| RAM 探针（差分 + 定点观察） | `scripts/ram_probe.py` | ✅ 代码完成（本次字段是脚本直读 RM 差分确认） |
| 冒烟测试 | `scripts/smoke_test.py` | ✅ 通过 |

**拳皇 ROM 还缺**：本项目不下载、不附带任何商业 ROM / BIOS。

---

## 2. 为什么走"白盒内核"路线

拳皇这类街机格斗跑在 59.6 帧/秒，1 帧 ≈ 16.8 毫秒。对比三种"AI 操控"方式：

| 路线 | 怎么工作 | 优点 | 致命短板 |
|---|---|---|---|
| **白盒内核（选它）** | 自己加载 FBNeo 的 libretro 内核，直接读 68K 工作 RAM，按帧下发摇杆 + 四键 | 零视觉延迟、帧级精确、可即时存档悔棋、可无头全速跑（训练时每秒几百~上千帧） | 只对模拟器内有效，不能直接上实机 |
| 纯视觉黑盒 | 截屏 → 模型 → 模拟键鼠 | 任何模拟器都能用 | 截屏+注入延迟 30~60ms 起步，确反、目押、连招几乎做不了 |
| 大模型直接玩 | VLM 看截图按键 | 好写、有节目效果 | 一次决策 0.5~2 秒 = 30~120 帧，连招/防御都不可能，只配当"慢脑" |

结论：**训练和竞技用白盒；以后想要"看起来像人"，用内存状态当老师，把快脑蒸馏成只看画面的视觉策略。**

### 快脑 + 慢脑的分层

```
             ┌────────────────────── 慢脑（可选，以后）──────────────────────┐
             │  大模型：看对局摘要 / 关键帧 → 战术建议、对手习惯、解说吐槽        │
             └───────────────────────────────┬──────────────────────────────┘
                                             │ 低频（每秒 0.2~2 次）
┌──────────┐   68K RAM 状态 + 画面   ┌───────▼────────┐  144 个离散动作  ┌─────────────┐
│  FBNeo   │ ──────────────────────► │   快脑 60Hz     │ ───────────────► │  FBNeo 内核  │
│ 游戏逻辑  │ ◄────────────────────── │ 规则 / 搜索 / RL │  (9 方向 × 16)  │  retro_run  │
└──────────┘                         └────────────────┘                  └─────────────┘
```

- **快脑**：每帧（可设 N 帧决策一次）从内存读血量、位置、硬直/动作状态、能量、计时，输出一个动作。
- **慢脑**：不参与逐帧操作。用来分析对手录像、给训练中的策略下指令、写解说。

---

## 3. 快速开始

环境已建好（`.venv`，Python 3.13 + numpy + pillow）。所有命令在项目根目录执行。

### 3.0 自由授权路线：Super Tilt Bro（免商业 ROM，已跑通 ✅）

**Super Tilt Bro** 是一款开源的 NES 平台格斗游戏（类似《任天堂明星大乱斗》的 8-bit 版本，把对手打出场外就赢），
源码采用 **WTFPL** 许可：<https://github.com/sgadrat/super-tilt-bro>，官网 <https://super-tilt-bro.com/>。

- **ROM**：`roms/stb/stb_igbik.nes`（524,304 字节，SHA-256 `6F077796…C95D40`），来自官网分享目录 <https://super-tilt-bro.com/shares/> 的 `stb_igbik.nes`（作者/社区在 WTFPL 下公开分享的 2.beta9 改版），无需任何 BIOS。
- **内核**：`vendor/nes/fceumm_libretro.dll`（快，~1000 fps）与 `vendor/nes/nestopia_libretro.dll`（兼容，~330 fps）都能直接加载。
- **已验证**：
  - 开机自动过标题 → GAME MODE(LOCAL) → OPTIONS → VS 选人 → 场地 FLATLAND → 对战开局（734 帧内完成，256×240，约 50 fps）；
  - 即时存档复位后两次读档 RAM 2KB 逐字节一致；同一输入序列重放 RAM + 画面逐字节一致（完全确定性）；
  - P1 输入真实生效：右走 44 帧后按 A 可命中 P2，HUD 百分比 +2%/击；对应 RAM 地址 `0x2C`（P1 伤害%）、`0x2D`（P2 伤害%），镜像 `0x6A`/`0x6B`；
  - 位置字段（2026-12-28 实测）：`0x05A0`=P1 x、`0x05A2`=P1 y、`0x05AD`=P2 x、`0x05AF`=P2 y（P1 左/右走 30 帧 x: 64→10/121；P2: 160→115/204；跳起 y: 128→114）；
  - 吞吐：FCEUmm ≈ 980~1500 帧/秒，Nestopia ≈ 330 帧/秒（含每帧读 RAM）。

**规则 AI（`STBBot`，自己读 RAM → 自己做决策 → 已能打出一次 KO ✅）**

- 策略：每 4 帧读一次 `position()`（x/y）+ `damage()`；离对手远（|dx|>16）就朝对手走，进距离就打一轮「按住 A 5 帧 + 松手 22 帧」。
- 实测细节：走近后第一下 A 会“推”对手 2px 但不算伤害（挥空），第二下起每下 +2%；一直按住 A 只出一下，必须松手再按；连打数轮会把对手击飞（P2 x: 162→185，+5%）。
- 成绩：对站立不动的 P2（木桩），AI 自动接近 → 连打（P2 0%→8%→10%→16%）→ **第 348 帧（5.8 秒）把对手打出界 KO 一次**；KO 后对手会掉一条命复活在顶层平台，这一段还没做（AI 会走下平台够不到）。
- 局限：只做“走位 + 平 A + 松手节奏”，没有防御/跳跃/选招/连招，也没处理多命局和平台高差。

**键位（游戏内手柄图）**：方向键=移动，上=跳，下=护盾，A=攻击（带方向出不同招），B=特殊技（带方向出不同招），START=确认/暂停，SELECT 未用。

**动作空间（16 个）**：`NOOP, LEFT, RIGHT, JUMP, SHIELD, ATTACK, SPECIAL, LEFT_ATTACK, RIGHT_ATTACK, LEFT_SPECIAL, RIGHT_SPECIAL, JUMP_ATTACK, JUMP_SPECIAL, JUMP_LEFT, JUMP_RIGHT, PAUSE`。
每个动作可同时用于 P1/P2 两个手柄端口（`env.step(p1_action, p2_action)`）——P2 不输入时站立不动（本地双人模式，不是 CPU）。

**快速运行**：

```powershell
# 自检：开机进对战 / 存档复位确定性 / 重放一致 / 伤害 RAM 字段 / 吞吐
.venv\Scripts\python.exe scripts/run_stb.py --selftest
.venv\Scripts\python.exe scripts/run_stb.py --core nestopia --selftest

# 让规则 AI（STBBot）自己打：读 RAM 坐标/伤害 → 自己走位、出拳，打到 KO 自动停
.venv\Scripts\python.exe scripts\run_stb.py --ai 1200

# 演示：P1 右走 44 帧，原地连按 A 攻击 P2，打印双方伤害%
.venv\Scripts\python.exe scripts/run_stb.py --demo

# 自定义脚本（帧数:动作名，逗号分隔）与随机探索
.venv\Scripts\python.exe scripts/run_stb.py --script "44:RIGHT,5:ATTACK,25:NOOP,5:ATTACK"
.venv\Scripts\python.exe scripts/run_stb.py --random 120 --seed 7
```

**Python 里用**：

```python
from ai_fighter.stb import STBEnv, STB_ACTIONS, STB_MEM

with STBEnv() as env:                 # 默认 FCEUmm；可传 core_path=.../nestopia_libretro.dll
    env.boot()                        # 自动过菜单，停在对战开局；同时保存 match_state 即时存档
    frame, info = env.step("RIGHT")   # 单帧步进；info["damage"] 已含白盒伤害百分比
    env.run_script("44:RIGHT,5:ATTACK,25:NOOP")
    print(env.damage())               # {'p1': 0, 'p2': 2, ...}
    env.reset()                       # 读即时存档瞬间回到对战开局（确定性）
    env.state() / env.load_state(s)   # 任意存档 / 悔棋
    env.read_ram()                    # NES 主 RAM 2048 字节
    env.screenshot("out/x.png")
```

**尚未做完 / 已知限制**：击飞、出界、胜负标志、双方位置/朝向/动作状态等 RAM 地址还没探；
P2 目前需要脚本或自对弈策略驱动，没有内置 CPU 对手；默认 `fceumm_region=Auto` 运行在 50Hz（PAL 时序），可用 `STBEnv(options={"fceumm_region": "NTSC"})` 切 60Hz。

### 3.1 准备 ROM（拳皇路线，自备）

把下面两个文件放进 `roms/`（文件名必须是 FBNeo 能识别的 romset 名）：

```
roms/
├─ kof98.zip     ← 拳皇98 的 FBNeo ROM 集（对应 game 名 kof98）
└─ neogeo.zip    ← Neo Geo BIOS（内核的 system 目录就是 roms/）
```

> ROM 请来自你自己合法拥有的卡带 / 主板转储。KOF97 同理放 `kof97.zip` 后用 `kof97` 作为 game 名。
> NeoGeoLauncher 的说明写了它同样读取 "MAME/FBNeo ZIP sets"，你 `Downloads` 里那套 zip 若匹配就能直接拷过来。

> **注意：FBNeo 跑任何 Neo Geo 游戏都必须要 `neogeo.zip` BIOS**（`sp-s3.sp1`、`sm1.sm1`、`sfix.sfix`、`000-lo.lo` 四个文件，属 SNK 版权）。换成免费 homebrew ROM 也绕不开，目前没有能让 FBNeo 通用运行的开源替代 BIOS。
>
> 不碰商业游戏 ROM 时的免费 homebrew 候选（同样需要自备 BIOS）：
> * **GladMort（demo²，PixelHeart）**——FBNeo 有专门驱动 `gladmort`（归类 Homebrew），拿到 zip 后直接能跑；
> * **The Perfect Fighter Neogeo**（Towea Studio，itch.io 免费 Demo v5）——真正的 1v1 格斗；
> * **Warrior Man**（NicoKlem，itch.io 免费，开发中）。
>
> 2026-12-27 实测：本机访问 itch.io 超时，这几个的下载页打不开；要走这条路需要能打开 itch.io 或另有文件来源。

### 3.2 冒烟测试（不需要 ROM）

```powershell
.venv\Scripts\python.exe scripts\smoke_test.py
```

会：① 用 2048 内核跑通「加载→跑帧→取画面→输入→存档→读档重放逐像素一致」；② 初始化 FBNeo 内核并打印系统信息。

### 3.3 跑 ROM、截图、测速度

```powershell
# 开机空跑 600 帧并截图，同时报告速度（实机速度的多少倍）
.venv\Scripts\python.exe scripts\run_rom.py kof98 --frames 600 --shot out\kof98_600.png

# 按脚本操作：投币 240 帧 → 按 START 10 帧 → 等 60 帧
.venv\Scripts\python.exe scripts\run_rom.py kof98 --seq "240x5c,10x5s,60x5" --shot out\title.png

# 在某局面下蹲轻拳 8 帧并把局面存成即时存档（供后面反复复盘 / 搜索）
.venv\Scripts\python.exe scripts\run_rom.py kof98 --seq "8x2A" --state-in out\fight.state --state-out out\fight2.state --shot out\punch.png
```

**操作脚本 DSL**：逗号分隔，每段 `<帧数>x<方向1-9><可选按键>`，方向用格斗小键盘记法（5=回中，2=下，6=前），按键 `A/B/C/D`，`s`=START，`c`=COIN。
例：`20x2A` = 蹲下轻拳按 20 帧；`6x6` = 向右走 6 帧；`10x5s` = START 按 10 帧。

### 3.4 找内存地址（血量、位置、状态……）

```powershell
# 定点观察：盯着两个候选血量地址，让 CPU 打你，看哪个往下掉
.venv\Scripts\python.exe scripts\ram_probe.py kof98 --state-in out\fight.state --watch 0x108239,0x108439 --watch-frames 600

# 全量差分：跑 120 帧（可带操作脚本），列出 64KB RAM 中所有变化区间
.venv\Scripts\python.exe scripts\ram_probe.py kof98 --state-in out\fight.state --frames 120 --out out\diff.txt
```

### 3.5 拳皇97 @ NeoGeoLauncher（现成模拟器，免 BIOS，已跑通 ✅）

FBNeo 跑 Neo Geo 必须要 `neogeo.zip` BIOS（本机没有）。改用现成模拟器 **NeoGeoLauncher 0.16**
（`tools/NeoGeoLauncher/`，免 BIOS，静态重编译原生运行），用你放在根目录的 `kof97.zip`
（副本 `roms/kof97.zip`）实测跑通：

```powershell
# 1) 重启游戏 → 自动过菜单 → 进入实际对战（P1=KYO 对 CPU）
.venv\Scripts\python.exe scripts\run_kof97.py boot

# 2) 在已进入的对局里跑简易莽夫 AI（--no-boot 不重启当前对局）
.venv\Scripts\python.exe scripts\run_kof97.py fight --no-boot --seconds 14

# 3) 只读当前血条百分比
.venv\Scripts\python.exe scripts\run_kof97.py hp

# 4) 白盒观测：F5 存档 → 解 NGLSTATE → 从 68K RAM 读血量/坐标/镜头/计时（--compare 顺带和截图血条对照）
.venv\Scripts\python.exe scripts\run_kof97.py state --compare

# 5) 距控 AI（白盒闭环）：重启 → 自动进对战 → 读 RAM 血量/坐标/计时自己打完整场 3v3（KO 自动截图）
.venv\Scripts\python.exe scripts\run_kof97.py fight --ram --seconds 210
```

**已打通的关键点**

| 环节 | 做法 | 实测 |
|---|---|---|
| 启动 | `neogeo-launcher.exe roms\kof97.zip --aes --scale 2` | 约 6s 停在 CHARACTERS RANKING 吸引画面 |
| 进对战 | START(Enter) → A → A → A → A → A×4 | 吸引画面 → MODE SELECT(TEAM PLAY) → HOW TO PLAY → 选人 3×3 → ADVANCED/EXTRA → MEMBER SELECT → ORDER SELECT → VS → 开打 |
| 发键 | **不要用 `keybd_event`**（SDL 收不到方向键/字母键）；改用 `PostMessageW(WM_KEYDOWN/WM_KEYUP)`：lParam = `1 \| 扫描码<<16`，方向键另加扩展位 `1<<24`，keyup 再加 `0xC0000000` | 内置菜单高亮移动/确认、游戏里走路与出拳（A/S/D/F）都生效 |
| 观测 A：截图 | 血条 = 窗口 y=72 一行的纯橙 `(255,149,4)`，P1 x∈[70,300]，P2 x∈[355,580]，满血 208px | `hp`：P1=208px P2=208px → 100%/100% |
| 观测 B：F5 存档 → RAM（白盒，见下） | `KOF97Env.save_state()` 发 F5 → 读 `states/a074c03d/slot1.state` → zlib 解出快照 → 0x100000 起 64KB 就是 68K 工作 RAM | RAM 血量 34/103=33% ↔ 截图 70px/208=34%（换算 69px）；坐标/计时均与截图吻合 |
| 简易 AI | `rush_ai`：向右贴近 → A 轻拳×2 + D 重腿；每轮读血条，对手掉血就贴身连打，不掉血继续压 | 14s 内把 CPU 从 100% 打到 85%，自己也被打到 K.O.（0%）——能打但很菜的基线 |
| 距控 AI（白盒） | `ram_ai`：`observe()` 每步读血量/坐标/计时 → 远走、中重腿、近连段、挨打拉后防、对手跳攻拉后防；KO 后自动等下一回合（计时重置 60s） | 实测完整 3v3 一场 4 回合：赢 1 回合（KO CPU），整场 1-3 告负（见 3.5.2） |

### 3.5.1 白盒观测：F5 存档 → NGLSTATE → 68K 工作 RAM（已通 ✅）

NeoGeoLauncher 没有读内存 API，但 **F5 写出的存档就是全量状态快照**，可以反向当内存读：

- 文件 `tools/NeoGeoLauncher/user/data/neogeo-launcher/states/a074c03d/slot1.state`（默认槽 1，F6/F7 换槽）
- 头 48 字节：`NGLSTATE` + version(1) + game hash(`0xa074c03d`) + … + u64 解压长度(8,992,766) + u64 压缩长度(446,504)
- 第 48 字节起是 zlib 流（`78 01`），解出约 9MB 快照；**快照按 68K 地址排布，offset 0x100000 起 64KB 就是 68K 工作 RAM**（AES 卡带 0x100000-0x10FFFF，2MB 镜像其余部分全 0）
- 代价：每读一次要发 F5 + 解 446KB 文件，约 0.15-0.3s，不能每帧读，但每秒 3-5 次没问题

| 68K 地址 | 字段 | 实测验证 |
|---|---|---|
| `0x1082AA` | P1 HP（0..103，满血 103） | 截图 80% ↔ 82/103；受击逐段递减 |
| `0x1084AA` | P2 HP | 100%→96% ↔ 103→99 |
| `0x10818A` | P1 世界 X（像素） | 走到舞台左边界 = 32 |
| `0x108196` | P1 屏幕 X（镜头内） | 左走撞边停在 32；与截图角色位置吻合 |
| `0x108198` | P1 Y（地面 216，跳起变小） | 按 UP：216→176→138→151→216 |
| `0x10838A` / `0x108396` / `0x108398` | P2 世界 X / 屏幕 X / Y | 与 P1 同构；L0 世界 382、屏幕 158 ↔ 截图吻合 |
| `0x10A8AC` | 高字节 = 回合倒计时 **BCD**（0x60=60 秒）；低字节 = 秒内帧计数（0..59） | 截图 59/58/57/55 ↔ 0x60/0x59/0x57/0x55 |

- 镜头 X = 世界 X − 屏幕 X（同一份快照里 P1/P2 算出来相等）；`dx = |P2_x − P1_x|` 就是双方距离。
- 用法：

```python
from ai_fighter.kof97 import KOF97Env
env = KOF97Env()
obs = env.observe()      # F5 → RAM 读取，返回 dict（血量/坐标/镜头/计时）
print(env.observe_str()) # 一行文本
env.load_state()         # 发 F8 读回当前槽 = 悔棋（注意读档后模拟器继续实时跑，别在中间再存档）
```

`observe()` 返回：`p1_hp, p2_hp, hp_max, p1_hp_pct, p2_hp_pct, p1_x, p1_y, p2_x, p2_y, p1_screen_x,
p2_screen_x, camera_x, timer, frame_in_sec`。

**局限**：没有按帧步进 / 不能加速（实时 1×）；每读一次状态要发 F5 约 0.15-0.3s；F8 读档可用 = 能悔棋，
但读档后游戏立即继续跑；角色动作/硬直、能量槽字段还没挖（目前只有血量/坐标/计时）。
想要帧级白盒（确反、连招、读帧训练）还是得回到 FBNeo 内核（FBNeo + `neogeo.zip`）。

### 3.5.2 白盒距控 AI `ram_ai` + 实打一整场 3v3（已通 ✅）

`KOF97Env.ram_ai(seconds, report_every)`（CLI：`run_kof97.py fight --ram --seconds N`）：
每一步先 `observe()` 读 RAM，再按规则出招，不截图。

| 条件（来自 RAM） | 动作 |
|---|---|
| `dx = |P2_x − P1_x| > 75` | 按 `P2_x − P1_x` 符号走 LEFT/RIGHT 0.18s |
| `46 < dx ≤ 75` | D 重腿 |
| `dx ≤ 46` | A → A → D 连段 |
| P1 HP 比上一次少（挨打） | 朝反方向拉后防 0.30s |
| P2 起跳（`P2_y ≠ 216`）且 `dx ≤ 95` | 拉后防 0.35s；远则继续走近 |
| P1 起跳 / 被击飞（`P1_y ≠ 216`） | 等落地 0.10s |

**回合/比赛流程（实测）**：
- **KO 判定**：被扣过头的一方血量会下溢，实测 `65527~65535`（= −9 ~ −1），所以 `p1_hp`/`p2_hp` 为 0 或 `> 103` 都算 KO；`round_state()` 返回 `ko` / `timeover` / `fighting`。
- **KO 之后**：WINNER 画面会把倒计时定格约 17 秒（血量保持下溢值），随后计时快速归 0 → 新回合重置回 60s（ROUND N 开场定格约 15s），败方换人满血 103，胜方延续残余血量并有少量回复（实测 30 → 50）。
- **检测新回合**：轮询 `round_state == fighting 且 timer ≥ 55`，最长等 45s；等不到即判定整场 3v3 结束（画面回到 CHARACTERS RANKING，RAM 全 0）。
- **KO 截图**：每次 KO 定格期间存一张 `out/kof97_run/ram_ko<n>_<P1|P2>.png` 作证据。
- `save_state()` 加了 3 次重试（连续 F5 约 1/20 概率有一次没被游戏接住）。

**实打战绩（2026-12-28，3 场完整 3v3，`out/kof97_run/ram_ai_match*.log`）**：
- 最终一场（`ram_ai_match3.log`，P1=KYO 队 vs CPU）：R1 **P1 赢**（34.7s，KO CPU，P1 剩 30 HP）→ R2 P2 赢（71.2s，Kyo 残血 50 被翻）→ R3 P2 赢（114.8s）→ R4 P2 赢（165.8s）→ 整场 **1-3 告负**。
- 前两场同样是「至少 KO 掉 CPU 一个角色，但整场输」；KO 画面见 `ram_ko1_P1.png`、`ram_ko3_P2.png`。
- **为什么打不过**：一次决策回路 = F5 存档 0.15–0.3s + 解析 + 动作 0.2–0.4s ≈ **0.7–1.3s**，期间游戏实时跑（≈ 40–80 帧），相当于每 1 秒才「看一眼」；CPU 近身压制时来不及防。下一步要赢，得减少 F5 次数（关键帧才读）、用 `load_state()` 悔棋搜索，或挖动作/硬直字段做确反。

### 3.5.3 拳皇97 @ FBNeo 无头内核（`neogeo.zip` 到位，帧级白盒 ✅）

把 `neogeo.zip` 放进 `roms/`（我复制了一份：根目录 `neogeo.zip` → `roms/neogeo.zip`）后，FBNeo 直驱路线通了：

```powershell
# 一次性冒烟：开机 → 投币 → 菜单 → 开打（约 5700 帧 / 10s 墙钟）；kof97 无头约 500-600 fps
.venv\Scripts\python.exe scripts\run_rom.py kof97 --frames 900 --shot out\kof97_fb_boot.png

# 帧级 AI 打整场（可复现，结果固定）：--gif 会顺便抽帧输出 highlights.gif
.venv\Scripts\python.exe scripts\run_kof97_fb.py --bot --gif

# 实时观看：开一个 tkinter 窗口，AI 按实机 59.18fps 边打边显示（自己控节拍，实测 59.2fps；关窗即停）
.venv\Scripts\python.exe scripts\watch_kof97_fb.py            # --scale 3 放大 / --speed 2 二倍速 / --frames N 自测

# 街机厅形态：霓虹招牌 + 街机框屏幕 + 底下两个手柄实时按键反馈（1P=AI 精确逐帧；2P=CPU 方向推断）
.venv\Scripts\python.exe scripts\arcade_kof97_fb.py           # 自测加 --frames 300

# 两个 AI 对打：1P+2P 各自投币入局，两边都由 AI 主动选 3 人、主动排序，再由 KOF97FBBot 逐帧下键打到开打
.venv\Scripts\python.exe scripts\arcade_kof97_fb.py --p2-ai
#   等价新写法：--p1-mode ai --p2-mode ai（1P/2P 都支持 ai / cpu / human；--rom 可指定插入的卡带 zip）
#   注意 CPU 含义：2P CPU = KOF97 游戏内置 CPU；1P CPU = 本地规则引擎（自适应）代打，因 KOF97 原生 CPU 固定在 2P 位
.venv\Scripts\python.exe scripts\arcade_kof97_fb.py --p1-mode cpu --p2-mode cpu
.venv\Scripts\python.exe scripts\arcade_kof97_fb.py --p1-mode ai --p2-mode ai
#   真人混打：1P 真人 vs 2P CPU（真人键盘 1P = WASD + J/K/L/U；2P = 方向键 + 1/2/3/4）
.venv\Scripts\python.exe scripts\arcade_kof97_fb.py --p1-mode human --p2-mode cpu
#   HTTP 模型实时接管一侧（每 20 帧同步问一次，任一侧都可用 --p1/p2-ai-kind http）
#   内置规则 AI 已去掉档位：自己选队 + 随战局切换打法（自适应）；HTTP 模型也会在赛前收到名单自己选 3 人并排序
.venv\Scripts\python.exe scripts\arcade_kof97_fb.py --p1-mode ai `
    --p2-mode ai --p2-ai-kind http --p2-url http://127.0.0.1:18760/v1 --p2-model mock-qwen3.5-9b
#   声音默认开（--mute 关；--volume 0.75 调音量）；录屏要带音轨就给窗口加 --audio-port 18770
#   新版选人/排序+对打有声样板：out\kof97_fb\arcade_ai_duel_select_order.mp4

# 其他卡带（无专属 AI 适配器）：通用卡带窗口，支持真人 + 2P CPU/真人；STB 自动进对战
.venv\Scripts\python.exe scripts\cartridge_window.py --cartridge stb_igbik --p2-mode human

# 录屏：把街机窗口客户区录成 MP4（GDI 抓屏 ~25ms/帧，30fps 实时，独立进程不占窗口帧时间）
.venv\Scripts\python.exe scripts\record_arcade.py --seconds 30 --out out\kof97_fb\arcade_duel_demo.mp4
#   --seconds 0 一直录 Ctrl+C 停 / --gif 顺便存半帧率 GIF / --crf 18 更高画质 / --fps 30（60 会跟不上抓屏速度）
#   带声音录屏：窗口加 --audio-port 18770 启动，再给录屏加 --audio-port 18770 --title ARCADE（免得抓到同为 AI-FIGHTER 的擂台窗）
.venv\Scripts\python.exe scripts\record_arcade.py --seconds 20 --title ARCADE --audio-port 18770 --out out\kof97_fb\arcade_sound_demo.mp4
```

**街机厅窗口 `scripts/arcade_kof97_fb.py`**：Canvas 画霓虹招牌/屏幕背框/手柄面板，屏幕画面用 `create_window` 嵌独立 `Label`（比 Canvas 图元省 ~5ms/帧，整窗 59.3fps）。
左「1P · AI」面板把 `bot.next_input()` 的每一帧 `(方向, 按键)` 原样打到摇杆+ A/B/C/D 灯上（A 轻拳红、B 轻脚黄、C 重拳青、D 重脚紫），底部显示 `输入：↓ + A` 和 `出招：气功波 236+A`；`--p2-ai` 时右「2P · AI」面板同样逐帧点亮真实按下的键（不是推断），两面板在开局阶段还会实时显示 AI 的菜单操作提示（选人/排序）。不加 `--p2-ai` 仍是 1P AI vs CPU：右面板方向由 `p2_x/p2_y` 帧间位移推断，AI 掉血时亮「命中！AI 被击中」——CPU 的按键字节由引擎内部读取、不对外暴露，所以不点亮具体键。
开场 READY 定格期间（`timer` 停在 60）AI 待机不下键，避免输入被冻结期吃掉。整场 3v3 打完后，若 25 秒没有进下一回合，街机窗口会自动重置机台、重新双 AI 投币选人开打。

**必杀技库 `MOVES`（`ai_fighter/kof97_fb.py`，实测在 Kyo 上有效、Ryo/Benimaru 等通用指令）**

| 键名 | 指令 | 触发逻辑 | 实测 |
|---|---|---|---|
| `fireball` 气功波 | 236 + A（↓↓↘↘→A…） | 中远距离 105≤|dx|≤240 牵制 | Kyo 荒咬 / Ryo 虎煌拳（白色冲击波）都出得来 |
| `dragon` 升龙 | 623 + C（→→↓↓↘↘C…） | 对手跳入（p2_y<216 且 |dx|≤85）对空；近身每 26 帧轮换 | Kyo 鬼焼き：火柱升起、-15 HP |
| `spin` 旋风腿 | 214 + D（↓↓↙↙←←D…） | 中距离 60~105 与近身轮换 | Kyo 胧车：升空旋转踢 |

`KOF97FBBot` 逐帧吐出必杀指令队列（`self.seq`），出完有 `recover` 硬直；`bot.move_count` 统计次数、`bot.announce` 给 UI 显示招式名。测试一回合：气功波 17 次 / 升龙 9 次 / 旋风腿 21 次。

**实时观看窗口 `scripts/watch_kof97_fb.py`**：FBNeo 无头内核每帧 读 RAM → `KOF97FBBot.next_input()` 决策 → 下键 → `frame.to_rgb()` → tkinter `Label` 显示（608×448，最近邻放大 2 倍）。标题栏实时显示 `AI(1P) HP : HP CPU(2P) | 计时 | 比分`；KO 写日志并自动接下一回合；每帧处理约 8.4ms（复用同一个 `PhotoImage` + `paste`，每帧新建要 18ms 跟不上 59fps）。
`KOF97FBBot` 为此拆出了逐帧接口：`bot.reset(obs)` + `bot.next_input(obs) -> (方向, 按键)`（批量 `bot.play(max_frames)` 仍可用，两者同一套策略与冷却）。

**2P AI 接口（两个 AI 对打，已通 ✅）**

`KOF97FBEnv.step(direction, buttons, frames=1, p2=None)`：`p2=(方向, 按键)` 时，同一帧里 P1 和 P2 的按键掩码一起交给内核 `core.wait(n, mask1, mask2)`，两边都是白盒逐帧输入（不需要挖 CPU 的按键缓存，2P 也不靠走位推断）。

`KOF97FBBot(env, side=2)`：同一套策略，自动换成 2P 视角——`view(obs)` 把 1P↔2P 的血量/坐标对调，朝向按 `dx = 对手x - 自己x` 判断，`_flip`（自己面朝左）时出招队列里每个方向经 `mirror_dir()` 左右镜像（236→214、623→423 之类），所以 2P 往左打时也能出气功波/升龙/旋风腿。用法就三行：

```python
b1, b2 = KOF97FBBot(env), KOF97FBBot(env, side=2)
o = env.obs()
d1, k1 = b1.next_input(o); d2, k2 = b2.next_input(o)
env.step(d1, k1, 1, p2=(d2, k2))        # 两个 AI 各出一招，同一帧塞进内核
```

无头验证（`out\_probe_duel.py`）：side=1 与 side=2 对打 1623 帧，f600 HP 58:84、f1200 34:31，回合结束 P1=3 / P2=252（KO）——1P 气功波 25 / 升龙 5 / 旋风腿 11，2P 气功波 23 / 升龙 3 / 旋风腿 13，两边必杀都出得来。街机窗口加 `--p2-ai` 即用这个接口：右侧面板标题变「2P · AI」，同样逐帧点亮摇杆方向和 A/B/C/D 键、显示 `出招：气功波 236+A`（不再标注「CPU 按键不可见」）。以后要接外部/模型 AI，只需每帧给出 `(方向, 按键)` 塞进 `p2=`（或 `p1`），接口不变。

**真·双 AI 入局：主动选人 + 主动排序（已通 ✅）**

之前 `--p2-ai` 虽然右面板标着「2P · AI」，但实测只投了 1 个币、只有 1P START——那是 1P AI 打 CPU，2P 手柄输入根本不被引擎接受（单币单人局 2P 是 CPU）。现在 `KOF97PreMatch`（`ai_fighter/kof97_fb.py`）按帧把整个开场流程走出来：

- **双人入局**（实测 MVS/FBNeo）：开机 2700 帧 → 1P 投币 → 2P 投币（pad2 的 COIN/SELECT）→ 1P START → 2P START → 1P A 过 INFORMATION → 1P A、2P A 选 ADVANCED → 双方同时进入 MEMBER SELECT。验证：开打后两边都不动 60 帧 HP 都是 103（没有 CPU 偷打），只给 pad2 发 4/6，`p2_x` 从 208 变 126 再回来——2P 确实由侧 2 AI 输入驱动。
- **MEMBER SELECT 主动选人**：1P/2P 各有自己的光标（RAM `0x05d4/0x05d5` 与 `0x07d4/0x07d5` 是行列，27 格线性循环；按 6/4 左右移 ±1、2/8 上下移 ±9），每格确认按 A（按住 4 帧 + 冷却 20 帧）、每移一格按方向 3 帧 + 冷却 10 帧，开场先 18 帧「观察角色表」——不是等倒计时随机；同一角色不能重复选，所以两队格子互不重叠。
- **ORDER SELECT 主动排序**：双方选满 3 人后等 200 帧过场，再各自移动游标按 A 定「先锋」「次锋」，剩下一人自动大将。RAM：`0xa84b`/`0xa85a` 是 1P/2P 已确认阶段位（`mask&3==3` 完成），`0xa850`/`0xa853` 与 `0xa863`/`0xa862` 是两阶段游标（1P 6 增 4 减，2P 镜像 4 增 6 减）。实测顺序生效：1P 日本队排「二阶堂红丸→草薙京→大门五郎」，2P 饿狼队排「东丈→特瑞→安迪」，开打首回合上场正是红丸 vs 东丈（截图 `out\_sel\94_fight_live.png`）。
- **队伍方案 `plan_from(ref, taken=...)`**：内置自适应 AI 用 `adaptive` 自己随机选一支不重叠的经典队伍；HTTP AI 的选人由 `choose_http_plan()` 在赛前直接问模型（给 27 人名单，模型回复 3 个编号或角色名，按出场顺序排；失败才回退到经典队伍/顺延不重叠队）；`plan_order_names(plan)` 给出「先锋/次锋/大将」中文名。
- **街机窗口接入**：开机/投币菜单无头快进到 MEMBER SELECT（约 5~9 秒），之后的选人、排序、VS 画面都在窗口主循环里实时逐帧跑，两个手柄面板同步显示/点亮 AI 的菜单操作（`选人：饿狼队 移光标 → 特瑞`、`排序：按 A 定先锋 → 东丈`）。音频广播端口在快进前就打开，录屏脚本可随窗口启动连接。
- **擂台接入**：`scripts/arena.py run` 每场改成 `boot_to_match(two_players=True, p1_plan=..., p2_plan=...)`，两边都真实投币入局；内置自适应 AI 自己随机选队，HTTP AI 赛前直接问模型自己选 3 人和出场顺序（失败才回退到不重叠备用队）。
- **单人模式（不加 `--p2-ai`）**：同一套 `KOF97PreMatch(two_players=False)` 让 1P AI 主动选人/排序，2P 仍是 CPU，右侧面板显示「CPU 自动选人/排序」。
- 有声录屏样板：`out\kof97_fb\arcade_ai_duel_select_order.mp4`（32s，680×858 H.264+AAC，选人→排序→VS→开打，平均音量 -22.3dB）。

**声音与录屏音轨（已通 ✅）**：之前没声音是两处断链——① `ai_fighter/libretro_core.py` 的音频回调 `_on_audio_batch/_on_audio_sample` 只累加字节数，PCM 直接丢掉，窗口也没接任何音频输出；② `scripts/record_arcade.py` 的 ffmpeg 带 `-an`，录出来的 MP4 没有音轨。现在的方案（零第三方依赖）：
- **采集**：`LibretroCore.collect_audio=True` 时回调把 PCM 追加进缓冲，`take_audio()` 取走 s16le 立体声；默认关（只计数不拷贝，无头批量跑不受影响）。FBNeo 实际输出 `av_info.timing.sample_rate=47994.98Hz`、每帧 3244 字节（811 样本），采集开销 <0.05ms/帧。
- **播放**：`ai_fighter/winaudio.py` 的 `WaveOutPlayer` 用 ctypes 调 `winmm waveOutOpen/PrepareHeader/Write/...`，4 个 1024 帧缓冲排队（约 85ms 延迟），声卡停摆/设备失效自动静默降级不崩。街机窗口每帧把 `take_audio()` 喂进去；自测 59.2fps（每帧处理 11.4ms，加声音前 10.9ms）；无设备时打印「音频不可用：…」照常运行。
- **录屏配音**：`ai_fighter/audiocast.py` 的 `PcmBroadcaster` 在街机窗口里开本地 TCP 端口（`--audio-port 18770`）后台线程广播 PCM，`record_arcade.py --audio-port 18770` 让 ffmpeg 以第二输入 `-f s16le -ar 47995 -ac 2 -i tcp://127.0.0.1:18770` 接入，编码 AAC 160k / 48kHz 立体声，`-shortest` 与画面同时结束。实测 20 秒录屏：600 帧 / 20.4s = 29.5fps，音轨 20.01s、平均 -20.0dB、峰值 -4.2dB；样板 `out\kof97_fb\arcade_sound_demo.mp4`（680×858、H.264 + AAC）。音频与画面起点误差一般在 0.1 秒内。`watch_kof97_fb.py` 仍未接声音（无声观看）。

**录屏 `scripts/record_arcade.py`**：独立进程把「AI-FIGHTER · ARCADE」窗口的客户区（680×858：招牌 + 街机屏幕 + 两个手柄面板，不含 Windows 标题栏）录成 MP4。抓屏用 Win32 GDI（屏幕 DC → `BitBlt` 到内存位图 → `GetDIBits` 取 bgr0 原始字节，约 23-26ms/帧；PIL `ImageGrab` 要 ~75ms/帧只能到 12fps，已不用），原始帧经管道喂 `ffmpeg -f rawvideo -pix_fmt bgr0 -c:v libx264 -preset veryfast -crf 20 -pix_fmt yuv420p -movflags +faststart`，按 `t0 + n/fps` 对齐节拍、每 15 帧重认窗口坐标（窗口被挪也跟得上），结束时正常封口。实测 900 帧 / 30.1s = 29.9fps（真·实时）→ 4.2MB；30 秒样板 `out\kof97_fb\arcade_duel_demo.mp4` 录到了 1P(Kyo) 气功波对轰、COUNTER 反击和最后的 K.O.。注意窗口不能被别的窗口盖住（抓的是屏幕像素），录前先把街机窗口提到前面。

**AI 擂台：模型识别 + Elo 排行榜（`ai_fighter/arena.py` + `scripts/arena.py` + `scripts/arena_ui.py`，已通 ✅）**

让多个 AI 通过统一接口「加入」拳皇97 对打并排名。三个文件：`ai_fighter/arena.py`（选手适配器 / 模型识别 / 对局裁判 / Elo 存储）、`scripts/arena.py`（CLI：报名、查看、开赛、看榜）、`scripts/arena_ui.py`（图形界面：卡带插槽 + 两侧玩家配置 + 排行榜 + 一键循环赛，AI 自动登记）。产物在 `out\arena\`：`contestants.json`（报名表）、`leaderboard.json` / `leaderboard.md`（排行榜，每场结束自动更新）。

**图形入口（不用敲命令）`scripts/arena_ui.py`**（窗口标题「AI-FIGHTER · AI 擂台 & 卡带机台」，深色 1480×900，左右两栏各 378px；中间留 680px 空位给街机窗口停靠）：
- 三个入口：① 双击项目根目录 `打开AI擂台.bat`；② 街机厅窗口「AI-FIGHTER · ARCADE」右上角霓虹招牌旁的 **「AI 擂台」按钮**（`arcade_kof97_fb.py` 里的 `open_arena()`，拉起独立进程）；③ 命令行 `.venv\Scripts\python.exe scripts\arena_ui.py`。
- **无边框窗口（`ai_fighter/window_chrome.py`）**：擂台主界面与街机窗口都去掉了 Windows 系统标题栏。擂台主界面取消最大化，固定 1480×900，右上角只保留 `— ✕`（最小化 / 关闭）；独立启动的街机窗口保留 `— □(禁用) ✕`。按住顶部标题/招牌区域可拖动窗口；Win32 下补 `WS_EX_APPWINDOW` 保留任务栏按钮，最小化后可从任务栏还原。
- **左栏「AI 擂台」**：
  - **卡带插槽**（`ai_fighter/cartridge.py`）：下拉切换当前卡带；「插入 ROM…」选自己的 `.zip`（FBNeo 街机集）/ `.nes`（NES），只登记路径、不复制也不改你的 ROM 文件；「移除」只是从卡带架隐藏（不删磁盘文件）；当前卡带显示系统、内核、适配器、路径和能力说明，记录在 `saves\cartridges.json`。项目 `roms\` 下已有的 `kof97.zip`、`stb\stb_igbik.nes` 会被自动扫描。
  - **玩家配置 1P / 2P**：1P、2P 都可选 AI / CPU / 真人。说明：**2P CPU 是 KOF97 游戏内置 CPU**；**1P CPU 是本地规则引擎（自适应）代打**——KOF97 原生 CPU 只占 2P 位（单币单人局的对手），选 1P CPU 不需要 AI 设置，界面会明确注明「本地规则引擎代打 1P」；1P CPU + 2P CPU 也能自动对打。切换卡带时按适配器动态限制：KOF97 全开放；通用 FBNeo 街机 / NES 只开放 1P 真人、2P CPU/真人（基础运行，无 AI 适配）；Super Tilt Bro 本地双人只开放真人。**选 AI 才展开该侧 AI 设置**：AI 来源 = 内置自适应规则 AI（唯一身份 `KOF97FBBot`，不再显示档位；自己选队并在战斗中按战局切换稳健/压制/游斗）或 OpenAI 兼容 HTTP 接口（填 Base URL / API Key → 点「识别模型」→ 用下拉列表选择接口返回的模型，未识别或接口地址改动后必须重新识别；HTTP 模型赛前也自己选人排序）。**两边都选 AI 时，两侧各自独立配置、各自识别/核验**；任一侧没配好点开打会明确提示是哪一侧缺什么。
  - **中间内嵌的街机待机外壳**：AI 擂台启动约 30ms 后自动拉起 `arcade_kof97_fb.py --standby --owner-hwnd <主窗口HWND>`，不再是独立窗口，而是用 Win32 `SetParent` + `WS_CHILD` 真正内嵌为主窗口的客户区子窗口（去掉 `WS_EX_APPWINDOW`，任务栏只留 AI-Fighter 一个按钮），定位在主窗口客户区正中 (400, 21)；显示 STANDBY 待机画面（STANDBY / AI 擂台·街机待机中 / READY 闪烁 + 左右「待机中」手柄面板）。内嵌后街机自身的右上角「AI 擂台」入口与 `— □ ✕` 全部取消，只使用主窗口右上角的 `— ✕` 统一控制；左栏开战入口是一块克制的街机风亮金按钮（Canvas 自绘：10px 圆角亮金底色 `#ffd23f`、细亮描边、左右各两小段深青像素短线、居中深色粗体字「▶ 开始实时对战」带单层暖色投影；悬停更亮、按下变暗；不再带「（街机窗口）」后缀，也没有额外状态行；运行状态写在日志里），点击卡片任意位置开打。**点击「开始实时对战」时 KOF97 不再先杀待机子进程**：待机外壳继续垫在下面，新对局窗口（同为 680×858 内嵌子窗口）嵌进来时用 `SetWindowPos(HWND_TOP)` 盖在待机窗口上面，避免新窗口启动首 1~2 秒中间整块黑屏；对局窗口关闭后自然重新露出待机外壳（待机进程常驻复用）；底部 1P/2P 手柄面板在正式对局窗口创建时就提前画好，赛前开机快进/选人/排序/对战全程显示；赛前快进阶段屏幕区显示「赛前：AI 正在自己选人 / 排序…」提示，手柄状态行同步显示「赛前：开机 / 投币快进中…」。主窗口关闭时一并清理待机/对战时子进程（`taskkill /T /F` 连 `.venv` 启动器派生的真实 Python 子进程一起结束）。其他卡带仍先结束待机子进程再拉起 `cartridge_window.py`。
- **开始实时对战**：按配置拉起独立街机窗口（KOF97 走 `scripts/arcade_kof97_fb.py --rom <卡带> --p1-mode … --p2-mode … --owner-hwnd <主窗口HWND>`，其他卡带走 `scripts/cartridge_window.py --cartridge <id> --p2-mode …`），日志/玩家身份/PID 滚在下方「擂台日志 / 观战播报」。**KOF97 街机完全内嵌进 AI 擂台主窗口**：街机窗口 680×858 用 Win32 `SetParent` 设为擂台主窗口的 `WS_CHILD` 子窗口，不是独立顶层窗口（无独立任务栏按钮、无自己的窗口控制键，点击左右栏不会被盖住，主窗口移动/最小化/关闭自动带着走；主界面固定 1480×900 不可最大化）。主窗口四个外角通过 Win32 `SetWindowRgn` 裁成 16px 圆角（`window_chrome.round_window_corners`）；左/右大面板为 10px 圆角（`RoundedPanel`：Canvas 圆角底 + 内部 Frame，高度随内容自适应），面板内 1P/2P 卡片为 8px 圆角，开战按钮同为 10px 圆角，整体圆角层级统一。**启动速度**：`ai_fighter/__init__.py` 改为 PEP 562 按需导出（只 import 子模块不再连带加载 libretro_core/neogeo 重模块）；`arena_ui.py` 在 30ms 后就拉起街机待机子进程（原 350ms）；`arcade_kof97_fb.py --standby` 延迟到正式对战路径才导入 Pillow/FBNeo 内核/HTTP AI 重模块，待机外壳只加载 tkinter，明显缩短中间街机待机画面的等待时间（它仍是独立子进程，需要单独启动第二个 Tk 并绘制机台，因此通常仍比主界面晚 2~3 秒出现；KOF97 对局结束后复用一直垫在下面的待机子进程，不再重新拉起）。内嵌状态取消街机右上角「AI 擂台」与 `— □ ✕`，统一由主窗口右上角 `— ✕` 控制；街机手柄面板底部只保留一行当前动作/招式/状态提示（`输入：方向 + A/B/C/D` 与摇杆/按键灯重复，已移除）；直接命令行单独启动街机窗口（不带 `--owner-hwnd`）时仍是独立无边框窗口并保留这些按钮、按工作区居中。`record_arcade.py` 查找窗口时也会枚举子窗口，内嵌后仍可按标题找到街机画面录屏。支持 AI vs AI（内置/HTTP 任意组合）、AI vs CPU、AI vs 真人、真人 vs CPU、真人 vs 真人；真人开打后接管键盘（1P：W/A/S/D + J/K/L/U；2P：方向键 + 1/2/3/4；选人排序由机台自动完成）。
- **右栏「排名」**：只保留 **排名 · Elo 排行榜**（# / 模型型号 / Elo / 场次 / 胜-负-平 / 胜率，选中行在底部显示峰值、回合、胜率、打法指纹与状态；排行榜标题栏右侧显示更新时间与「开始循环赛」按钮，顶栏不再放刷新/开赛按钮）。**不再有单独的报名表单和报名列表**：左侧 AI 身份已经由接口识别/内置自适应确定，开打时把实际用到的 AI 按模型型号自动登记进 `contestants.json` 与排行池（唯一内置 `KOF97FBBot` 启动时常驻），不需要重复报名。「开始循环赛」在后台跑 `arena.py run --first-to 2 --decide-every 20`，开跑前会把左侧当前校验通过的 AI 侧自动同步登记，逐行滚进日志，结束自动刷新；界面不再提供刷新按钮（插卡/开打/循环赛结束自动刷新，外部改动可按 F5）；单独一局实时对战只做观战/试玩，不改 Elo；测试钩子 `ARENA_UI_AUTORUN=1` 仍保留。

**卡带插槽与适配器（诚实边界）**

- 支持格式：`.zip`（FBNeo 内核 `vendor\fbneo\fbneo_libretro.dll`，Neo Geo 游戏需同目录或 `roms\` 有 `neogeo.zip` BIOS）、`.nes`（FCEUmm 内核）。不支持的格式、把 `neogeo.zip` 当游戏卡带、缺少 BIOS 都会在界面里明确提示而不是静默失败。
- 目前**只有拳皇97 有完整 AI 适配器**（RAM 读血量/位置/选人光标 + KOF97FBBot/HTTP 选手 + 主动选人排序 + 双人入局）。拳皇98 等其他 FBNeo ROM 可以插卡并通用运行（真人键盘操控，2P 可选 CPU=不送 2P 键），但 **AI 选项不会出现**——没有假装能打，要 AI 打 KOF98 得另写它的 RAM 映射/AI 适配。Super Tilt Bro 会自动快进到对战开局，同样是通用真人运行。
- 通用卡带窗口 `scripts/cartridge_window.py` 键盘：1P = W/A/S/D + J(拳)/K(脚)/L(重拳)/U(重脚)，Enter=START，Backspace=SELECT/投币；2P 真人 = 方向键 + 1/2/3/4；默认从开机画面开始（STB 自动到对战）。
- ROM 版权：项目不下载、不附带任何商业 ROM/BIOS；`kof97.zip` / `neogeo.zip` 是你自备并放在项目里的。

```powershell
# 1) 登记内置规则 AI（唯一身份 KOF97FBBot，自适应打法；UI 启动时也会自动保证它在榜）
.venv\Scripts\python.exe scripts\arena.py init-builtins

# 2) 报名 OpenAI 兼容接口的 AI（本地 llama-server / Yao 127.0.0.1:7180/v1 / 云端 API）
#    不再接受 --id / --name：握手识别接口返回的 model，并直接以该型号作为唯一身份
.venv\Scripts\python.exe scripts\arena.py join --kind http --base-url http://127.0.0.1:7180/v1 --api-key <token>
#    接口返回多个模型时用 --model 指定，但必须在接口返回列表内（手填列表外的名字会被拒绝）
.venv\Scripts\python.exe scripts\arena.py join --kind http --base-url http://127.0.0.1:18760/v1 --model mock-qwen3.5-9b

.venv\Scripts\python.exe scripts\arena.py list             # 看报名表（按模型型号）
.venv\Scripts\python.exe scripts\arena.py run              # 全员循环赛（默认先胜 2 回合，每对打 1 场）
.venv\Scripts\python.exe scripts\arena.py run --a KOF97FBBot --b mock-qwen3.5-9b   # 只打一场
.venv\Scripts\python.exe scripts\arena.py show             # 打印排行榜（= out\arena\leaderboard.md）
```

**模型身份规则 & 怎么识别（诚实边界）**

- **AI 不允许手填 ID / 名称**：HTTP AI 的身份只能是接口识别出来的模型名称/型号——`GET {base_url}/models` 的 `data[].id` 列表里选一个（界面为只读下拉，CLI 用 `--model` 也只能选列表内的），拿不到列表时发一个 `max_tokens=1` 的 `/chat/completions` 探测并读响应体的 `model` 字段（单值才可用）。内置规则 AI 没有模型可探测，身份固定为 `KOF97FBBot`，如实标为内置规则引擎（非大模型）。
- **旧三档已归档**：`scripts/migrate_adaptive.py` 把旧 `KOF97FBBot/steady|rush|keepaway` + mock 数据整体备份到 `out\arena\archive_before_adaptive\`，新榜只含单一内置 `KOF97FBBot`；HTTP 模型下次使用时自动登记。早先手填 ID → 模型身份的迁移备份仍在 `out\arena\backup_before_identity\`。
- 只靠按键行为反推底层模型**不可靠**（同一模型换个 prompt 差异比换模型还大，而且可以伪装），所以模型身份只认接口真实返回的 `model` 字段；出招频率等统计只记作「打法指纹」（输入/分、跳/分、必杀/分、决策耗时），供看风格用，不作为身份证据。

| 报名类型 | 身份识别方式 | 榜单徽标 |
|---|---|---|
| `--kind http`（OpenAI 兼容接口） | 握手 `GET {base_url}/models` 读 `data[].id` 作为候选；必须从中选实际模型作为 ID/名称/chat model；无列表时用 chat 响应 `model` 字段 | `✅ 接口核验` |
| `--kind builtin` | 本项目自适应规则 AI，没有模型可探测，身份固定 `KOF97FBBot` | `🤖 内置规则`（非大模型） |

旧版「声明模型名 + 比对」字段仍保留在 `identify_http` 的返回里（`declared_model/model_verified/mismatch`）以兼容历史数据，但新报名不再走声明比对，而是「识别 → 从返回列表选 → 以它作为唯一身份」。本地 mock OpenAI 服务 `out\_mock_openai.py`（`http://127.0.0.1:18760/v1`，模型 `mock-qwen3.5-9b`）用于端到端验证界面识别/报名/HTTP 对打链路；它不调用任何真实模型。

**对局与裁判（`play_match`）**

- 统一选手接口：`reset(obs)` + 每帧 `act(obs) -> (方向, 按键)`；两边同时出键 `env.step(d1, b1, 1, p2=(d2, b2))`。
- 一场 = 先胜 `--first-to` 回合（默认 2，即三局两胜）；每回合满血 103、计时 60s，`_wait_live()` 等「双方满血 + 计时刚从 60 开始走」才开打（避开 READY 定格）。
- 判胜 `judge_round()`：谁 HP 下溢（>103）或 ≤0 谁被 KO；时间到/超时比剩余 HP；相同记平局（双方各 0.5 分，Elo 双边 K/2）。
- HTTP 文本模型选手 `HttpChatPlayer`：每 `--decide-every` 帧（默认 20 帧≈0.34s 游戏时间）问一次 `/chat/completions`（只回复一个动作英文名：APPROACH/RETREAT/BLOCK/WAIT/JUMP_IN/CROUCH_A/HEAVY_KICK/FIREBALL/DRAGON/SPIN），动作 → 逐帧指令宏（必杀按 `MOVES` 指令帧，按当前朝向镜像 236↔214），宏放完剩余帧原地站；解析失败兜底 APPROACH，连续 3 次 HTTP 失败本场作废不计排行。HTTP 是同步阻塞的，等模型回复时游戏帧不前进（双方同停，公平）。
- 内置选手 `profile` 默认 `adaptive`：按自己血量/对手血量/剩余时间实时切换稳健/压制/游斗策略（落后>25 转压制，领先>25 或领先且≤15 秒转游斗，均势稳健）；旧的 steady/rush/keepaway 仅保留命令行兼容，不再出现在 UI。

**Elo / 排行榜**

初始 1500、K=32：`Ea = 1/(1+10^((Rb-Ra)/400))`，`Ra' = Ra + K*(Sa - Ea)`。每场记录：时间、双方、回合比分（逐回合 胜者/方式/帧数/残余 HP）、Elo 前后、打法指纹。榜单按 Elo 降序，含峰值、场次、胜-负-平、回合胜负、胜率。

旧三档时代的历史实测（已归档，不再参与新榜；数据在 `out\arena\archive_before_adaptive\leaderboard.md`）：

| 排名 | 旧 AI 身份（模型型号） | 模型（核验） | Elo | 峰值 | 场次 | 胜-负-平 | 回合(胜:负) |
|---:|---|---|---:|---:|---:|---|---:|
| 1 | `KOF97FBBot/rush` | KOF97FBBot/rush · 🤖 内置规则 | 1532 | 1532 | 6 | 4-2-0 | 10:6 |
| 2 | `mock-qwen3.5-9b` | mock-qwen3.5-9b · ✅ 接口核验（本地 mock，非真实大模型） | 1496 | 1531 | 6 | 3-3-0 | 7:9 |
| 3 | `KOF97FBBot/steady` | KOF97FBBot/steady · 🤖 内置规则 | 1495 | 1531 | 6 | 3-3-0 | 9:9 |
| 4 | `KOF97FBBot/keepaway` | KOF97FBBot/keepaway · 🤖 内置规则 | 1477 | 1500 | 6 | 2-4-0 | 8:10 |

注意：现在每场由 AI 自己定选人/排序——内置自适应 AI 随机自选队伍，HTTP AI 在 MEMBER SELECT / ORDER SELECT 前先被问「选哪 3 人、什么顺序」再照着执行；只有模型失败/输出解析不出时才回退到不重叠的备用队伍。1P/2P 仍有轻微不对称，Elo 会带噪声——多打几轮（`--double` 交换 1P/2P，或重复 `run` / 再点「开始循环赛」）更稳。真实大模型用 `--kind http` 加入即可（界面里选 HTTP 接入方式填 Base URL / API Key → 「识别模型」→ 下拉选型号；本机 7180 端口（Yao 本地服务）要 `--api-key`，没有 token 时先用内置规则 AI 或任意 OpenAI 兼容服务（本地 llama-server 等）。榜单里的 `mock-qwen3.5-9b` 来自 `out\_mock_openai.py`（本地 mock 的 OpenAI 兼容服务，不调用任何真实模型）。

**FBNeo 下的字段（和 NGLSTATE 不是同一套偏移，差 ~0x71-0x73，别混用）**

| 68K 地址 | 含义 | 说明 |
|---|---|---|
| `0x108238` | P1 HP | **单字节** 0..103；`0x108237` 是别的标志位（0/253 跳），不要按 u16 读 |
| `0x108438` | P2 HP | 单字节；KO 时下溢成 0xFE/0xFF（254/255），按 `>103` 判 KO |
| `0x108117` / `0x108125` | P1 世界 X / Y（地面 216） | 同 NeoGeoLauncher 那套的换算关系 |
| `0x108317` / `0x108325` | P2 世界 X / Y | |
| `0x108123` / `0x108323` | P1 / P2 屏幕 X | 镜头 X = 世界 X − 屏幕 X |
| `0x10A83B` | 回合倒计时 **BCD 秒**（0x45=45s） | `0x10A83A` = 秒内倒计帧 |

**FBNeo MVS 菜单流程（实测）**：开机 ~2700 帧 → INSERT COIN → 投币（SELECT）→ START → INFO 教学页 → A → SELECT FROM TWO MODES → A（ADVANCED）→ MEMBER SELECT（倒计时 ~15s，不操作会随机组队）→ ORDER SELECT（~5s）→ VS → ROUND 1（开场定格 ~7s，计时停在 60）。
`KOF97FBEnv.boot_to_match()` 已封装：约 5730 帧 / 10-15s 墙钟走到对战；`KOF97FBEnv.obs()` 每帧返回 `p1_hp, p2_hp, p1_x, p1_y, p2_x, p2_y, timer, dx, camera_x`。

**帧级规则 AI `KOF97FBBot`（每帧读 RAM → 出招，无延迟）**
- 距离 `|dx| ≤ 60`：蹲轻拳（2A）连点；`60 < |dx| ≤ 95`：重腿 D（朝对手方向）；`|dx| > 95`：走近；偶尔远距离跳入（9+C）
- 挨打（HP 掉）→ 拉后防 14 帧；对手跳过来（P2_y < 216 且 |dx| ≤ 70）→ 下重拳（2C）对空
- 打完立刻回读一帧状态再决策：决策间隔 1 帧（60fps 下 16.7ms），对比 NeoGeoLauncher 的 0.7-1.3 秒

**战绩（`out/kof97_fb/`，可复现，跑两次结果完全一致）**

| 回合 | 结果 | 用时 | 剩余 |
|---|---|---|---|
| R1 | P1 胜 | 940 帧（计时剩 36s） | P1 72 |
| R2 | P1 胜 | 1622 帧（计时剩 19s） | P1 **2** 险胜 |
| R3 | P2 胜 | 79 帧（计时剩 57s） | P2 89 |
| R4 | P1 胜 | 652 帧（计时剩 43s） | P1 87 |
| R5 | P2 胜 | 2011 帧（计时剩 12s） | P2 **5** 险胜 |
| R6 | P1 胜 | 85 帧（计时剩 57s） | P1 92 |

合计 **P1 4 - 2 P2**（6 回合，20923 帧，墙钟 66s）。产物：
- `out/kof97_fb/highlights.gif`（608×448，6 回合 KO 集锦，~11 MB）
- `out/kof97_fb/storyboard.png`（6 回合 KO 画面拼图）
- `out/kof97_fb/match_ko<N>_<P1|P2>.png`（逐回合 KO 截图）

**注意**：`ESC` 可开关模拟器内置菜单（菜单只认 PostMessage 发的 A/B/方向键）；窗口右上角偶尔会被系统通知浮层盖住，
截图会带进来，不是游戏画面；F5 会在画面左上角弹出 `SAVED TO SLOT 1` 提示，KO 截图里带这行字属正常。

---

## 4. 按键映射（FBNeo Classic 布局，已对照 libretro 源码）

| 街机 | 含义 | 方向键 / RetroPad 键 | 位 |
|---|---|---|---|
| 摇杆 上 / 下 / 左 / 右 | | UP(4) / DOWN(5) / LEFT(6) / RIGHT(7) | 4~7 |
| A | 轻拳 | B(0) | 0 |
| B | 轻脚 | A(8) | 8 |
| C | 重拳 | Y(1) | 1 |
| D | 重脚 | X(9) | 9 |
| START | 开始 | START(3) | 3 |
| SELECT | 投币（MVS）/ Select（AES） | SELECT(2) | 2 |

`ai_fighter/neogeo.py` 里已经封装好：

```python
env.press(2, "A", frames=8)          # 蹲轻拳 8 帧
env.press(6, "CD", frames=2)         # 向右 + 重拳重脚
env.play_script("240x5c,10x5s,90x5")
# 给 RL / 搜索用的离散动作空间：9 方向 × 16 种按键组合 = 144
action = action_id(2, "A")           # 0..143
direction, buttons = decode_action(action)
env.step(pad_mask(direction, buttons), p2_mask)   # 单帧步进
```

---

## 5. 内存说明

- FBNeo libretro 的 `RETRO_MEMORY_SYSTEM_RAM` 对 Neo Geo 直接返回 **"68K RAM"** 块（通常 64KB），CPU 地址 `0x100000` 对应偏移 0：`offset = addr68k - 0x100000`。
- 68K 是大端；不过拳皇的血量、计时、按键缓冲区都是单字节，先按 `uint8` 看即可。
- KOF98 候选地址（来自金手指资料，**待验证**，见 `ai_fighter/memmap.py`）：
  - `0x108239` —— 1P 血量
  - `0x108439` —— 2P 血量
- **KOF97 已实测字段**（NeoGeoLauncher F5 存档 → NGLSTATE → 68K 工作 RAM，见 `3.5.1` 与 `ai_fighter/memmap.py` 的 `KOF97_VERIFIED`）：
  - `0x1082AA` / `0x1084AA` —— 1P / 2P 血量（0..103，满血 103，u16 大端）
  - `0x10818A` / `0x108196` / `0x108198` —— 1P 世界 X / 屏幕 X / Y（地面 216）
  - `0x10838A` / `0x108396` / `0x108398` —— 2P 世界 X / 屏幕 X / Y
  - `0x10A8AC` —— 高字节回合倒计时 BCD（0x60=60 秒），低字节秒内帧计数
- **KOF97 @ FBNeo 已实测字段**（`ai_fighter/memmap.py` 的 `KOF97_FBNEO`，见 `3.5.3`）：
  - `0x108238` / `0x108438` —— 1P / 2P 血量（**单字节** 0..103；注意和 NGLSTATE 的 0x1082AA/0x1084AA 不是同一偏移）
  - `0x108117` / `0x108125`、`0x108317` / `0x108325` —— 1P / 2P 世界 X / Y；`0x108123` / `0x108323` 屏幕 X
  - `0x10A83B` —— 回合倒计时 BCD 秒（`0x10A83A` = 秒内倒计帧）
- 验证流程：进练习/对战后存档 → `ram_probe.py --watch` 观察 → 确认后把 `memmap.py` 里对应条目的 `verified` 改成 `True`，再补位置、朝向、动作状态、能量槽、计时等。
- 内存里的"招式状态 / 硬直帧"这类变量要靠差分找规律（出招前后、命中前后对比），找到后写进 `memmap.py` 并记下说明。

---

## 6. 路线图

| 阶段 | 目标 | 验收标准 |
|---|---|---|
| **M0 内核通路** | 无头驱动 FBNeo，加载 KOF98，截到正确画面，按键有反应，存读档可复现 | 冒烟测试 + `run_rom.py` 截图看得到游戏画面；同一存档 + 同一操作序列两次重放 RAM/画面完全一致 |
| **M1 状态探针** | 找出并验证血量、双方位置、朝向、动作/硬直状态、能量槽、计时、胜负标志 | `memmap.py` 中 KOF98 关键变量全部 `verified=True`；写一个 `scripts/state_dump.py` 打印结构化对局状态 |
| **M2 规则 Bot** | 读状态 → 规则策略：接近、跳入、对空、防御、确反、简单连招宏、能量管理；先打赢 CPU 低难度 | 对 CPU 难度 1~3 胜率稳定；能录一段对局回放 |
| **M3 学习型快脑** | 用即时存档做并行环境，PPO 自对弈 / 模仿学习；RTX 2070 8G 足够跑小型 CNN/MLP 策略 | 训练曲线；对 M2 规则 Bot 胜率超过 50% |
| **M4 表现层（可选）** | ① 带观看窗口的实时对战（60fps 不加速）② 叠加层显示血量/决策/置信度 ③ 慢脑 LLM 解说与战术建议 ④ 只吃像素的蒸馏策略 | 能录屏展示；慢脑不拖慢快脑 |

---

## 7. 待你确认（之前问过、还没收到答复，先按默认做了）

1. **路线**：默认走白盒（读内存 + 帧级输入）。想要纯视觉黑盒请说一声。
2. **目标**：默认先把"能打赢 CPU / 普通玩家"做出来，再谈自对弈学习。
3. **游戏**：默认先做 **KOF98**（系统成熟、资料多），KOF97 用同一套内核切换即可。
4. **ROM**：本机没有找到拳皇 ROM。你手里有的话放进 `roms/` 后告诉我，我接着做 M0 实测和 M1 探针。
5. **最新选择（2026-12-28）**：① FBNeo 缺 `neogeo.zip` 时先用 NeoGeoLauncher 跑通（3.5 / 3.5.2）；
   ② 你补了 `neogeo.zip` 后 → **FBNeo 无头内核帧级白盒也已跑通**（3.5.3），现在两条路都能跑：要快/要训练用 FBNeo（逐帧、10 倍速、可存档搜索），要实时观看用 `scripts/watch_kof97_fb.py`（FBNeo 画面实时投到窗口）或 NeoGeoLauncher 窗口版。

---

## 8. 目录结构

```
AI-Fighter/
├─ ai_fighter/
│  ├─ libretro_core.py   # 通用无头 libretro 前端（ctypes）
│  ├─ stb.py             # STBEnv：Super Tilt Bro（NES, WTFPL）环境封装
│  ├─ ngl.py             # NeoGeoLauncherEnv：现成模拟器窗口/截图/PostMessage 发键
│  ├─ kof97.py           # KOF97Env：自动过菜单进对战 / 血条读数 / 简易莽夫 AI / observe() RAM 观测
│  ├─ nglstate.py        # NGLSTATE 存档解析：F5 存档 → 68K 工作 RAM 字段（血量/坐标/计时）
│  ├─ neogeo.py          # NeoGeoEnv：动作空间、脚本 DSL、截图、存档、RAM
│  └─ memmap.py          # KOF97/98 内存地址表（候选 → 验证）
├─ scripts/
│  ├─ smoke_test.py      # 无需 ROM 的冒烟测试
│  ├─ run_stb.py         # Super Tilt Bro：自检 / 演示 / 脚本 / 随机动作
│  ├─ run_kof97.py       # KOF97 @ NeoGeoLauncher：boot / fight / hp / state
│  ├─ run_rom.py         # 跑帧 / 操作脚本 / 截图 / 存读档
│  └─ ram_probe.py       # RAM 定点观察与全量差分
├─ tools/
│  └─ NeoGeoLauncher/    # 现成模拟器 0.16（免 BIOS；user/ 下是它的缓存与存档）
├─ roms/
│  ├─ kof97.zip          # 你的 KOF97 romset 副本（商业 ROM，不入库）
│  └─ stb/stb_igbik.nes  # Super Tilt Bro 2.beta9（WTFPL 官网分享版，不入库）
├─ saves/                # 内核存档（不入库）
├─ out/                  # 截图、差分结果等产物（不入库）
├─ vendor/
│  ├─ fbneo/fbneo_libretro.dll
│  ├─ nes/fceumm_libretro.dll / nestopia_libretro.dll   # NES 内核
│  └─ 2048_libretro.dll  # 仅用于冒烟测试
├─ .venv/                # Python 3.13 + numpy + pillow
└─ README.md
```

## 9. 参考

- Super Tilt Bro：官网 <https://super-tilt-bro.com/>、分享 ROM 目录 <https://super-tilt-bro.com/shares/>、源码仓库 <https://github.com/sgadrat/super-tilt-bro>（WTFPL）。
- FBNeo libretro 源码（`libretro/FBNeo`）：Neo Geo 输入映射在 `retro_input.cpp`，`retro_memory.cpp` 中 `HARDWARE_SNK_NEOGEO` 的 `"68K RAM"` 即 `RETRO_MEMORY_SYSTEM_RAM`。
- DIAMBRA Arena 把 KOF98 UMH（Taito Type X 版）封装成了 Gym 环境，思路同样是"像素 + RAM 状态 + 离散动作"，可作同类参考；但它不是 Neo Geo 的 97/98，且需要注册和其自有运行环境。
- KOF98 金手指地址来源：<http://www.hackrom.cn/html/3/620.html>（仅作线索，必须实测）。

## 10. 许可

本项目源码采用 MIT License，见 [LICENSE](LICENSE)。商业游戏 ROM/BIOS、第三方模拟器与 libretro 内核（`vendor/`、`tools/NeoGeoLauncher/`、`roms/` 中的受版权文件）不随仓库分发，请自行合法获取。Super Tilt Bro 为 WTFPL 开源项目。