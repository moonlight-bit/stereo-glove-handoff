# 双目手部跟踪与无线数据手套

## 最新进度

| 链路 | 实测 | 入口 |
|---|---|---|
| ACZ7015 双目采集到 DDR | 每眼 640×480，连续 6,000 对，64.15 FPS，零跳号、重复和溢出 | [VGA60 板端包、RTL 与复测](modules/vision/vivado/vga60/) |
| 手指关节角度 | 每眼 640×720，实拍回放 92/144 帧，开启补检 110/144 帧 | [关节角度与应变回退](integration/JOINTS.md) |
| 刚性腕标 | 合成三维定位测试 | [腕心定位](integration/PL_WRIST.md) |

**64.15 FPS 仅覆盖双目采集。** 高速版改变了传感器裁切窗口，需重新标定并适配驱动，才能验证实时关节角度帧率。两版位流、驱动和标定不能混用。

## 原始交接记录

接手日期为 2026-12-19。当前可以在 PC 上回放单指实验，在 ACZ7015 上继续调试双目视觉。**双指动态实测、无线手套 PCB、IMU 与视觉融合尚未完成。** 下方英文文档和原比赛报告记录的是上游项目能力，本交接版本的进度以这里为准。

## 第一次运行

从仓库根目录执行，建议 Python 3.10+、Node.js 18+，无需板卡。安装依赖时建议使用独立虚拟环境。

```sh
python -m pip install numpy opencv-python pillow
python handoff/verify.py
```

脚本依次跑标记跟踪、双指合成与负样本、三维手部运动学、关节滤波和两段真实录像回放。交接时两段单指录像各 72 帧，均未误报双指。旧记录有 93/144 帧返回结果，本地回放 110/144 帧返回结果，其中 18 帧靠图像补检。无真值，不能用作角度准确率。双指的 120 帧正样本为合成数据。

| 任务 | 从哪里开始 |
|---|---|
| 板端启动条件、复现、故障排查 | [交接指南](handoff/START.md) |
| 手套硬件、接线和待测参数 | [硬件方案](handoff/HARDWARE.md) |
| 视觉算法、网页、姿态模型和测试 | [marker_ingress_v2](modules/vision/vivado/optimized_xyz/software/marker_ingress_v2/) |
| 最新配套 bit、HWH、时序和资源 | [overlay](handoff/overlay/) |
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
