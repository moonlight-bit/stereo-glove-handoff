# 双目手部跟踪与无线数据手套

## PianoMotion · ACZ7015 / J6 钢琴教学

**[从这里接手 · 最新结果和任务清单](modules/piano/NEXT.md)** · [双手四指操作](modules/piano/FOUR.md) · [25 键实测与复测命令](modules/piano/WIDE.md) · [桌垫定位贴](modules/piano/output/pdf/PianoMotion-Mat-A4.pdf)

双手四指实验已在原 A4 完成 11/11 步，光轴深度约 72 cm，练习段四指同时有效 61.16 Hz。扩大到 C3–C5 后，纸外桌面试验通过 4/7 步，四指有效 32.86 Hz。钢琴桌垫已下单，下一轮先验证两端的跨手双音和四音。实物键距、触纸表现与稳定性待测。

[演奏与实弹记录](modules/piano/MUSIC.md) · [双手与多指上板验证单](modules/piano/MULTIHAND.md) · [J6 打包与冷启动](modules/piano/J6.md) · [离线编谱](modules/piano/score_editor.html) · [A4 练习纸](modules/piano/output/pdf/PianoMotion-A4.pdf) · [画面预览](modules/piano/preview/concert.png)

原教学入口 `coach.py` 用 PCLK 双目和 J6 联合位流驱动七白五黑键盘。金色 Shadow Hand 按谱示范右手五指，青色手只对右手食指、中指的实测落键评分。支持单音、双音、橙贴定位、移纸后自动校正和练习小结。两只模型分别代表教师与学生。双手四指和 25 键试验使用独立入口，尚未合入曲谱教学。

一次 48 秒实弹中通过 34 步，含 19 个双音。第 4 至 30 秒双指及橙贴同时有效约 62.27 Hz，含重定位的全程约 50.53 Hz，J6 实际换页 52.38 Hz。最后的分区搜索与画面优化已做离线和板端测试，仍需同步采集长测。详见 [测试口径](modules/piano/MUSIC.md) 和 [原型边界](modules/piano/README.md)。

[同屏显示与纸面定位](modules/piano/CONCERT.md) · [独立 HDMI 工程](modules/vision/vivado/hdmi/README.md)。下方的相机基线、独立 AB30 与 J6 联合位流各有配套驱动。运行钢琴教学请使用上方 J6 流程。

## 接手双指动捕

当前实测基线为 **VGA 档位 5 · PCLK 120 MHz · 自动曝光 · 双眼 PL 色块提取**。板卡 ACZ7015 配两路 OV5640。食指从根到尖贴红绿蓝，中指贴蓝红绿。每根手指输出一个三维弯曲角。按下列顺序可先复算数据，再上板。

1. **先在电脑上复核**。从仓库根目录运行以下命令。使用 Python 3.10 或更新版本，只需标准库。前两条核验位流和 16 秒实测记录，最后一条生成板端与电脑端配套运行包。打包时请指定尚不存在的文件名。

   ```sh
   python modules/vision/vivado/vga60/pclk/verify.py
   python integration/verify_pclk_motion.py
   python integration/stage_pclk_motion.py VGA64_PCLK_Motion_fb41121a.zip
   ```

2. **再上板**。按[冷启动、实时跟踪和复测步骤](integration/VGA60_PCLK.md)操作。已有配套位流且处于 READY 5 时直接启动动捕。切勿热重载或并行运行原图预览。网页地址为 [127.0.0.1:18765](http://127.0.0.1:18765/)，在运行接收器的电脑上打开。
3. **继续开发**。从同步后的 `main` 切出自己的分支。视觉端从[匹配算法](modules/vision/vivado/vga60/runtime/MATCH.md)和[板端入口](integration/software/ps/vga_joints.py)开始。仿真或游戏端优先看[双指角度协议](contracts/vga60_joints.md)和[实测 CSV](integration/vga60_pclk_windows.csv)。需要原始采集逻辑时看[位流、仿真和时序](modules/vision/vivado/vga60/pclk/README.md)。

目前最需要验证的是不同光照及遮挡下的完整率、佩戴零位和有真值的测角误差，以及 F103 应变和 IMU 联调。仓库里的 16 秒数据可复算吞吐与波动，不能作为角度真值。新实验请另存记录，保留本版参数和报告用于对照。

## 最新进度

| 链路 | 实测 | 入口 |
|---|---|---|
| ACZ7015 双目采集到 DDR | 每眼 640×480，连续 6,000 对，64.15 FPS，零跳号、重复和溢出 | [VGA60 板端包、RTL 与复测](modules/vision/vivado/vga60/) |
| VGA 双指关节角度 | 自动曝光，双眼 PL 提取色块，PS 几何与角度，PC 收到 1,023/1,026 帧双指有效，16 秒平均 63.94 FPS | [运行与复测](integration/VGA60_PCLK.md) · [早期固定曝光版](integration/VGA60.md) |
| 手指关节角度 | 每眼 640×720，实拍回放 92/144 帧，开启补检 110/144 帧 | [关节角度与应变回退](integration/JOINTS.md) |
| 刚性腕标 | 合成三维定位测试 | [腕心定位](integration/PL_WRIST.md) |

**64.15 FPS 是双目采集速率。** 计入两根手指同时有三维观测的帧，才能评估双指有效帧率。两版位流、驱动和标定不能混用。

## 原始交接记录

接手日期为 2026-12-19。原版本可在 PC 上回放单指实验，在 ACZ7015 上调试双目视觉。无线手套 PCB、IMU 与视觉的实物联调仍未完成。下方英文文档和原比赛报告记录的是上游项目能力。

## 旧版 640×720 和单指回放

从仓库根目录执行，建议 Python 3.10+、Node.js 18+，无需板卡。安装依赖时建议使用独立虚拟环境。

```sh
python -m pip install numpy opencv-python pillow
python handoff/verify.py
```

脚本依次跑标记跟踪、双指合成与负样本、三维手部运动学、关节滤波和两段真实录像回放。交接时两段单指录像各 72 帧，均未误报双指。旧记录有 93/144 帧返回结果，本地回放 110/144 帧返回结果，其中 18 帧靠图像补检。无真值，不能用作角度准确率。双指的 120 帧正样本为合成数据。

| 任务 | 从哪里开始 |
|---|---|
| 640×720 旧版启动条件、复现、故障排查 | [旧版交接指南](handoff/START.md) |
| 手套硬件、接线和待测参数 | [硬件方案](handoff/HARDWARE.md) |
| 视觉算法、网页、姿态模型和测试 | [marker_ingress_v2](modules/vision/vivado/optimized_xyz/software/marker_ingress_v2/) |
| 640×720 版 bit、HWH、时序和资源 | [旧版 overlay](handoff/overlay/) |
| 标定板、原始图像与参数 | [A4 棋盘格](handoff/A4_Chessboard_10x7_25mm.pdf) · [标定数据](handoff/calibration/) |
| 实拍与回放 | [三对双目帧](handoff/three_pairs/) · [单指数据及分析](glove_analysis/) · [关节曲线](glove_analysis/joint_v2.png) |
| 原有工程 | [应变](modules/strain/) · [IMU](modules/imu/) · [融合](modules/fusion/) · [仿真](simulation/) · [原比赛报告](handoff/original-report.docx) |

![三维手部界面截图，模型演示不代表五指实测](handoff/hand_joint.png)

建议先复测单指，再测双指伸直、弯曲、交叉及遮挡，同时用 RK-033 做一路台架实验。按各自任务建立分支，提交时带上输入样本、命令和结果。数据含实验现场图像，请保持仓库私有。禁止提交登录凭据或本机配置。

本仓库以 [MARDIO1/fpga-hand-teleoperation](https://github.com/MARDIO1/fpga-hand-teleoperation/tree/bbdce7174e74738b199cd69c6f8efb2122306cf8) 为基础，合入本地未提交的相机 RTL、诊断、网页、标定、跟踪和回放工作。为独立交接采用快照，不含上游 Git 历史。保留原作者和第三方许可，未经核实请勿公开再分发。

---

## 以下为上游 README

# FPGA Hand Teleoperation

ACZ7015/Zynq-7015 hand-observation pipeline developed as four independently testable modules and one final board integration.

## Ownership

| Area | Responsibility | Standalone result |
| --- | --- | --- |
| `modules/vision` | Camera preprocessing and wrist XYZ output | Packaged vision IP and module test bitstream |
| `modules/strain` | Five-channel strain acquisition and preprocessing | Packaged strain IP and module test bitstream |
| `modules/imu` | MPU6050 six-axis acquisition, PL timestamps and ARM attitude estimation | Packaged acquisition/packet IP, module test bitstream and PC viewer |
| `modules/fusion` | Camera/IMU/strain fusion and hand-state reconstruction | Packaged fusion IP and module test bitstream |
| `integration` | Frame synchronization, PS control and final ACZ7015 design | The final combined bitstream |

Each module owns its sources, simulation, data, Vivado test project and exported artifacts. A module bitstream proves that module on hardware; it is not linked into the final image. `integration/vivado` consumes packaged IP from the module areas and is the only place that produces the combined board bitstream.

## Repository rules

- Keep cross-module packet formats in `contracts/`.
- Keep reproducible sources and build scripts in Git; generated Vivado/HLS runs stay ignored.
- Small deterministic samples may be committed. Raw videos and large datasets stay outside Git and are described by a manifest with checksums.
- A change to a shared contract must update its version and all affected tests.
- The production path remains floating-point until measured performance or resource use requires a change.

## Current baseline

The repository starts with the validated floating-point fusion core, its independent ACZ7015 overlay, the PS UDP bridge and the MuJoCo virtual-hand simulator. Vision and strain owners can migrate only the parts they want into their clean module areas.

The [MPU6050 prototype](modules/imu/README.md) adds a standalone six-axis/raw-plus-attitude stream. It remains separate from vision, strain and fusion; its measured throughput and known calibration/display interruptions are recorded in the module status document.

## Current vision standalone result

[Vision compact XYZ v0.1.0](modules/vision/vivado/compact_xyz/README.md) is the
selected 2026-10-26 board release for stereo color recognition and experimental
distance/XYZ reconstruction. It does not change the shared contracts or fusion integration.
