# ACZ7015 HDMI 显示参考

**先选用途。** 只接钢琴画面时，先看 [720p 输出 RTL](display_lite/hdmi_720p_lite.v)、[状态跨时钟同步](display_lite/hdmi_status_cdc.v)、[引脚约束](../constraints/hdmi.xdc) 和 [彩条程序](ab30/start_diagnostic_hdmi.py)。如只需离线复核，运行 `python -B verify.py`。冷启动测试显示器才需要 AB30 位流。

**禁止在 PCLK 动捕运行时启动 AB30 脚本。** 本目录保留独立显示参考设计，未改动 [PCLK 版本](../vga60/pclk/README.md) 的位流、校验或板端采集。原 PCLK 不含显示外设。需要同时运行钢琴教学和动捕，请按 [J6 联合版说明](../../../piano/J6.md) 生成独立位流，使用 [piano_j6.tcl](piano_j6.tcl) 的专用 MM2S。

## 接线与数据路径

- ACZ7015 / xc7z015clg485-2，Vivado / Vitis 2025.2。AXI Stream 100 MHz 输入 RGB565，TUSER 标首像素，TLAST 标每行末像素，TKEEP 和 TSTRB 都为 3。8192 像素异步 FIFO 转至 74.25 MHz 像素域。有效 1280×720，总 1650×750，HS / VS 为正极性。输出到 HDMI_1 的 SIL9022A，PS I²C1 经 EMIO 初始化发射器。
- [display_lite/add_display_lite.tcl](display_lite/add_display_lite.tcl) 是历史四帧存储设计的 BD 片段，依赖已打开的独立 Compact V2 工程、6 路控制和 3 路存储接口，以及已加入 IP 仓库的 `marker_display_lite`。它接入显示 VDMA、渲染读取、[480 行补至 720 行](rtl/vga_pad.v)、标注、状态 GPIO、时钟和约束。没有提供一键重建 AB30 整板的工程。
- 对于 [PianoMotion](../../../piano/display565.py) 的完整 720 行图，跳过补黑和相机标注。建议使用专用 MM2S 读取后台已写完的整帧，行跨度 2560 字节，每帧 1,843,200 字节。不要把复用中的 NumPy 画布直接交给异步扫描。需单独确认 DDR 地址所有权、缓存一致性和换帧确认。
- [hdmi_helper.py](../../software/ps/hdmi_helper.py) 可复用时钟、I²C 和发射器函数。旧例程的 `start_vdma` 使用 `0x43000000`，这里是采集通道，不能直接调用。AB30 显示读写 VDMA 为 `0x43010000`，渲染读取为 `0x43020000`，标注核为 `0x43c30000`，状态 GPIO 为 `0x41210000`。GPIO 偏移 0 为累计欠载，偏移 8 的最高位为锁定，其余位为格式错误数。

## 离线复核

以下命令从本目录执行。Python 使用 NumPy。保留仓库相对目录，部分测试复用现有 VGA 驱动中的定义。

```sh
python -B verify.py
```

检查 AB30 的 bit / HWH 摘要、寄存器地址和显示帧存储数，执行四套驱动共 28 项离线测试。Windows 上在 Vivado 命令行环境启动 PowerShell，执行 `.\simulate.ps1` 运行三个 XSim 测试。验证记录包括状态计数跨时钟、两帧带背压补黑、720p 像素逐点比对及错误恢复。输出在 `build/sim`。

可选的独立 IP 重建命令在已配置 Vivado 和 Vitis 环境后执行。先创建并进入本目录的 `build` 子目录。

```sh
vivado -mode batch -source ../display_lite/package_hdmi.tcl
vitis-run --mode hls --tcl ../display_lite/run_hls.tcl
```

本次离线验证通过三项 XSim 测试、HDMI IP 完整性检查和标注核 C 仿真、综合、IP 导出。未重新做整板布局布线或板测。另附 `verify_pixels.tcl` 和 `cosim.tcl` 供后续对照。

## AB30 独立板测

[AB30 校验清单](ab30/hashes.json) 对应原位流 `36eab7d2` 和 HWH `29a57cca`，控制器能力号 `0x600b`。它是双目 VGA 约 30 对/秒、HDMI 720p60 的历史版本。使用原板 PYNQ 环境、双 OV5640、HDMI_1 和预留的 `0x1e000000–0x1effffff`。预留区不得与 Linux RAM 或其他使用者重叠。

1. 确认已冷启动，板上无其他位流或视频服务占用，无活动 DMA。若启动过其他位流或停止失败，先保留日志，按冷启动流程恢复。不要热切换。
2. 保持仓库目录结构，在板上本目录运行 `sudo python3 -B ab30/start_diagnostic_hdmi.py`。该程序会加载 AB30、配置 SIL9022A、填入彩条并启动持续扫描。确认彩条、四边和中线正常，锁定位有效，错误计数没有持续增加。
3. 可执行一次 `sudo python3 -B ab30/capture_one_hdmi.py`，显示双目单帧，输出存放在 `ab30/build`。更新地址后重写 VSIZE 使 VDMA 锁存帧地址，再请求 park 切换。
4. 可选的旧版标注演示需编译板端匹配库。彩条成功后按下列命令测试。程序使用历史阈值，只做色块与配对标注，关闭 XYZ。程序结束后显示仍可能持续扫描，切回 PCLK 请冷启动。

```sh
mkdir -p ab30/build
g++ -std=c++11 -O2 -fPIC -shared ab30/marker_match.cpp -o ab30/build/libmarker_match.so
sudo python3 -B ab30/run_display_chain.py --mode full --frames 600
```

[原彩条](ab30/evidence/hdmi_color_bars.json) · [单帧](ab30/evidence/capture_one_hdmi.json) · [600 帧记录](ab30/evidence/full_600_summary.json)。当时完成速率 29.91 Hz，600 次显示提交、599 次确认，确认速率 29.95 Hz。结束时锁定，累计欠载计数 2、格式错误 0。脚本现已改用相对路径和配套校验，尚未重新上板。不要把 60 Hz 扫描当成 60 张新画面。

## 其他历史路线

| 目录 | 设计和使用边界 |
| --- | --- |
| [display_lite](display_lite/) | AB30 四个显示槽，写入完成后 park，切换确认并观察后续帧事件再复用旧前台 |
| [native5](native5/) | 原生 DVP 五缓冲探索版驱动，第五槽 `0x1e400000`。与 AB30 四槽不匹配，不含此变体位流 |
| [buffered](buffered/) | 原 D03，720 行图像由后台进程复制到双 bank，HLS 读出并叠加标注 |
| [zero_copy](zero_copy/) | 原 D04，720 行直接读取已锁定采集槽，等待 ACK 后释放旧槽，寄存器布局与 D03 不同 |

这些变体的 Tcl 为各自独立的接线参考，不能同时接入。D03、D04 共用 `hls_display/display_control.py` 的 720 行坐标规则，VGA 用 `display_lite/display_control.py` 的 480 行规则。变体导入时将本目录放入 PYTHONPATH，分进程运行，避免同名驱动互相覆盖。
