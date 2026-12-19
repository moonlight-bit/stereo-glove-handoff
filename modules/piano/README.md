# PianoMotion 双指教学原型

[设计与交接文档](../../handoff/PIANO_MOTION_PROJECT.md) · [视觉基线](../../integration/VGA60_PCLK.md) · [输入协议](../../contracts/vga60_joints.md) · [打印练习纸](output/pdf/PianoMotion-A4.pdf)

目标板为 ACZ7015。第一轮已在板上用合成数据跑通 C4（食指）→ D4（中指）→ C4（食指）。音名和手指同时正确才前进。当前只做逐音练习，未接 HDMI、声音或计时打分。画面中的两只手分别表示示范和练习者，当前观测能力限于一只手的两根手指。

![板上软件渲染的合成错指示例](preview/arm-wrong_finger.png)

图中两手都落在 D4。左侧金色的 3 表示应使用中指，右侧青色的 2 表示实际输入为食指。此图由 ARM 将模拟动作画到内存后保存，未接入实时相机。画面把输入手指对齐到对应键的中心，掌部和其余手指沿用模型推断。运动学、判键和显示分别测试。

## 复现板上测试

使用普通用户。测试只访问本目录，无需 PYNQ、相机、网络、MuJoCo 或管理员权限。板上已验证 g++ 7.3、Python 3.6、NumPy 和 Pillow。绘图需要 DejaVu Sans。先进入本模块所在目录。独立测试包预置了由原始 JS 导出的 build/refs.jsonl。如果直接从 Git 检出，可在有 Node 的电脑上从本目录运行 `node reference.cjs > build/refs.jsonl` 后带到板上，先创建 build 目录。Linux 完整仓库中有 Node 时 make test 也会生成缺少的参考文件。

```sh
make test
python3 -B fixtures.py
python3 -B piano.py --replay build/demo.jsonl --calibration build/keys.demo.json
python3 -B teaching_view.py
python3 -B benchmark.py
```

预期 13 项测试通过，240 帧回放中出现正确、错指、错键、正确、正确五次落键，最终进度 3/3。绘图程序在 build 下生成 correct、wrong_finger、wrong_key 和 untracked 四张 PNG。失跟图取自一根手指暂时缺失的片段。只有持续按键因超时被关闭时，事件流才额外发 lost。演示中没有扬声器输出。

Windows 本地复测使用 MinGW、Node 和含 NumPy、Pillow 的 Python。用以下 PowerShell 命令替代 make test。后续把 python3 改成对应的 python。

```powershell
New-Item -ItemType Directory -Force -Path build | Out-Null
g++.exe -std=c++11 -O2 -Wall -Wextra -pedantic -shared -static '-Wl,--export-all-symbols' core.cpp -o build/piano.dll
node.exe reference.cjs | Set-Content -Encoding ascii build/refs.jsonl
python -B test_piano.py -v
```

## 已验证的边界

2026-12-19 检查到 origin/main 与交接基线同为 `f962194b`。保留 PCLK 120 MHz、自动曝光与自动增益、档位 5、每眼 640×480，合帧顺序 R、L。使用 [pclk 校验清单](../vision/vivado/vga60/pclk/verified.json) 的 bit `fb41121a`、HWH `54aa9e0c`、[双目标定和颜色阈值](../../handoff/calibration/) 中的 stereo_vga5.npz 与 glove_pclk5.json，配套 [vga_joints.py](../../integration/software/ps/vga_joints.py)。未改动这些文件。已通过仓库的 verify.py 与 verify_pclk_motion.py，属于历史记录复核。

- [reference.cjs](reference.cjs) 从仓库的 hand_math.js 和 hand_view.js 获取参考。板上 C++ 对照 128 组姿态各 21 点，最大位置差 1.42×10⁻¹⁴ mm，投影差 1.14×10⁻¹³。该差值只度量数学移植的一致性。
- 两轮原有关节 JSONL 与仓库测试窗口按发送号、源帧号对齐。A 轮 990/1010 帧双指完整，B 轮 1023/1026。程序按有效指读取，23 帧仅中指可用。历史记录没有纸键真值，未用于测量触键准确率。原始采集数据不随测试包分发。
- ARM 端普通用户在独立临时目录中运行。下表为最近一次合成输入的分项用时，单位毫秒。无相机竞争、文件读取、显示搬运和 HDMI 输出，程序未按 64 Hz 限速。绘图只更新一只活动手，示范手随目标切换。

| ARM 软件路径 | 次数 | 均值 | P95 | 最大 |
| --- | ---: | ---: | ---: | ---: |
| 两指状态更新、教学判断及一次 FK | 1200 | 1.370 | 1.425 | 1.939 |
| 1280×720，背景命中缓存，局部重画练习手 | 180 | 15.069 | 15.282 | 16.093 |
| 切换提示、示范和键位，重建背景 | 32 | 86.435 | 89.897 | 90.379 |

60 Hz 每帧预算约 16.67 ms。即使局部重画也余量很小，切换提示耗时约五帧。后续保留独立判键循环，显示端只取最新完整状态。可先预生成常用背景，再尝试 C++ 图元或 PL 行缓存合成。单测时间不能换算成整机帧率。双指有效率、独立新画面率、屏幕刷新率、端到端延迟和十分钟稳定性均待整机实测。

## 板卡与恢复

- `python3 -B observe.py --seconds 2` 以普通用户只读查看本次 Linux 启动 ID、启动时长、FPGA 管理器状态和关节文件是否更新。退出码 0 表示至少两条有效格式的新消息，2 表示未观测到连续发布。即使没有手也可能有新消息，both_reported 单独统计。operating 不能证明正确位流、两路摄像头或 DMA 已就绪。
- SSH 可用时优先只重启应用。受控相机程序正常收尾后检查 DMA 已停止。确实需要时可远程重启 Linux，重新连接后核对启动 ID 变化、运行时间和应用状态。软件重启不能保证相机掉电复位。本轮未实际重启、未改开机项，未开启看门狗。
- 没有确认冷启动、出现 DMA 停止失败或 FIFO 溢出时，保留日志，避免热加载、强制写寄存器和重复启动相机。系统失联且无独立控制通道时需要可控电源或现场断电。只有满足冷启动条件时才按[基线启动流程](../../integration/VGA60_PCLK.md)运行一次 boot.py，核对 READY 5 和 VDMA halted。一次只启动一个相机读取程序。
- 视觉进程运行后，可单独执行 `python3 -B observe.py --seconds 30 --record build/take01.jsonl`。只读 /dev/shm/joints.json，拒绝覆盖已有记录。日志含状态、三维点、角度与源编号，保留缺测。轮询可能跳过源帧。源进程重启后重开录制和判键会话。

## 下一次实物验证

1. A4 纵向按 100% 打印，量 100 mm 标尺和键盘长宽，贴平纸面。标称单键 24×120 mm。用相同机位的双目图获取 A、B、C、D 和 E、F 的 R 眼三维坐标。当前需要人工提供点坐标。四角顺序为左近、右近、右远、左远，E 和 F 仅作独立检查。X 向右、Y 向远、Z 向上。纸移动后重做平面标定。
2. 按食指红绿蓝、中指蓝红绿，从近到远贴标。分别记录轻触和自然悬空，覆盖不同键位与姿态。每指每种状态至少 10 组三点，在实测中增加不同落指次数。以 build/samples.demo.json 为字段示例，用独立实测数据建立 samples.real.json，来源写 measured。forward_mm 由各指实测末端贴纸至指腹的沿指方向距离估计。示例的 8 mm 偏移、2 mm 键缝余量、80 ms 超时、3 mm 拟合门限与分离门限只供模拟。不能把示例改名后当成实测。
3. 运行 `python3 -B calibrate.py samples.real.json build/keys.real.json`。刚体拟合检查纸面朝向和独立残差。末端点沿末段方向校正，减去触纸高度中位数，利用轻触 P95 和悬空 P05 间距设置按下和抬起的不同阈值。如果分布分不开，先查固定方式、标记位置和重建误差。软件不采用屏幕投影的 0.42 平移增益判键。
4. 用 `python3 -B piano.py --replay build/take01.jsonl --calibration build/keys.real.json` 离线检查，之后可在板上将 --replay 和文件名换为 `--live --seconds 30`。在线只接收最近 50 ms 内的同板关节消息。程序会拒绝合成标定。缺测、跳号、横向滑键、持续按住都不会凭空产生新按下事件。超时关闭按键后需先抬起。
5. 标定和测试分开。建议每键每指至少 10 次单击，另测悬空扫过、按住、相邻交替、同键换指、双指同时落下和遮挡恢复。用同步侧拍或触点记录接触时刻，视频标注手指身份，先固定时钟偏移和事件匹配容差，再按时间一对一匹配。报告命中、误触、漏检、错键、错指、失跟和覆盖时间。纸键若持续无法分离悬空与触纸，或独立测试达不到 95% 目标，优先评估触点或 MIDI 琴键。

## 后续 HDMI 集成

沿用 [视觉工程](../vision/vivado/vga60/build.tcl) 的 PL 采集和色块处理。三角重建和逐指角度保留在 ARM。三点可提供两段方向和一个无符号弯曲角，无法独立解出掌姿和每个关节。旧几何 IP 的参数与本轮标定不一致。

- 现有 GP0 控制时钟 100 MHz，HP0 为 64 位采集路径。控制地址已用 0x43000000、0x41200000、0x40400000、0x43C20000、0x43C40000、0x43C60000。采集预留 0x1E000000 至 0x1EFFFFFF。旧 hdmi_helper.py 会重用采集 VDMA 和缓冲区，不能直接运行。新通道需单独验证 AXI 地址和连续内存分配。可评估 HP1，避免与采集共用固定地址。
- [旧 HDMI 约束](../vision/vivado/constraints/hdmi.xdc) 与相机引脚按封装脚编号初查无重号。须再复核板级复用、电压和方向。16 位视频数据，M1 像素时钟、P6 DE、N1 HS、P1 VS、P5 BL，J3/K2 为 I²C。核对 PS I²C1 EMIO 和 SIL9022A 配置。720p60 像素时钟 74.25 MHz，控制、采集与显示分开同步复位，完整帧在消隐期切换。
- RGB565 双缓冲需 3,686,400 字节，单读可见像素约 110.6 MB/s。若逐帧重写还须另计写带宽和总线开销。原视觉实现余量为 18,521 LUT、61,434 FF、96 DSP、30.5 BRAM36，原建立和保持裕量分别为 +0.870 ns 和 +0.053 ns。新增逻辑尚未综合。纸键通过后优先测试 ARM 提交命令、PL 逐行合成的混合方案，重新布局布线并验证欠流、跨时钟域和时序。
