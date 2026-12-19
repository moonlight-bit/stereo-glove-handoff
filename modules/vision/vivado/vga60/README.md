# ACZ7015 双目 VGA 采集

使用自动曝光版本进行实时跟踪，见 [PCLK 双指动捕与复测](../../../../integration/VGA60_PCLK.md)。双眼均在 PL 端提取色块，正式复测的双指有效帧率为 63.94 FPS。

当前源码保留 OV5640 自动曝光和自动增益，调整了数据更新边沿，并将 HREF 与数据一起锁存在输入寄存器中。重建对应 [120 MHz PCLK 版](pclk/README.md)。下方 `board/`、`results/trace_4300e758_*.json` 和 `verify.py` 仍对应固定曝光的 256 行基准版。首次恢复自动曝光的位流和记录留在 [aec](aec/README.md)。请分别部署和校验。

以下为采集基准。模式 5 的[双目标定](calibration/README.md)和[实时双指角度与实测](../../../../integration/VGA60.md)使用同一实测位流。

在 12 组时序中，模式 5 的实测最高稳定速率为 **64.15 对/秒**。每眼 640×480 RGB565，拼接后 1280×480，每对 1,228,800 字节。仅测到 DDR，未验证曝光同步、颜色还原、三维精度或动捕输出频率。

|模式|帧对|DDR 帧对/秒|PL 帧对/秒|跳号 / 重复 / 溢出|
|---|---:|---:|---:|---|
|3|600|59.88265|59.88284|0 / 0 / 0|
|5|1800|64.15344|64.15356|0 / 0 / 0|
|5|6000|64.15349|64.15353|0 / 0 / 0|
|5，自检入口|1200|64.15417|64.15354|0 / 0 / 0|

[6000 对测试](results/trace_4300e758_6000.json)首尾间隔 93.51 秒，源帧号、两眼 VSYNC 与拼接计数各增加 5999，PL 帧间隔 15587～15588 µs，载荷 78.83 MB/s。每帧检查 614400 像素、行尾、帧头、VDMA 停稳和缓冲区租约。每眼七行采样 CRC32 得到各 6000 个不同值，末帧两眼各 480 行均有变化。逐帧字段依次为单调秒、源序号、PL 微秒、两眼 VSYNC、拼接计数、两眼采样 CRC32 和状态高四位。另附[时序筛选记录](results/profiles.jsonl)。

## 板端运行

复制 [board](board/) 内全部文件到 ACZ7015 的独立目录。确认 PYNQ 2.4、DDR 预留 0x1e000000 至 0x1effffff、无其他读者。不要与网页、HDMI 或旧相机服务并行。该版本不驱动 HDMI，不修改开机配置。

~~~sh
cd /home/xilinx/native60_capture_4300e758
# 仅刚开机且无活动位流时执行，已加载本版则跳过
sudo python3 cold.py
sudo python3 start_capture.py --frames 6000
# 固定约 60 Hz 的对照测试
sudo python3 start_capture.py --profile 3 --frames 600
~~~

模式 5 使用 HTS 1776、VTS 526，模式 3 使用 HTS 1800、VTS 556。两者使用 0x3036=75，垂直裁切 0x01ea 至 0x05b9。需重新标定，不能复用 640×720 参数。部分初始化会缺字节，直接启动曾报 0x1400。启动器检查三秒字节、行、拼接和像素计数，失败重试，模式 5 持续失败则回退到 3。有限帧结束后 VDMA 停止。运行中发生 DMA 或门控错误要保留现场，禁止强行续读。曾遇热加载后 FPGA Manager 报 write init error，此时停止 PL 访问，断电重启后按冷启动步骤恢复。

## 本地复核与重建

在仓库根目录使用 Python 3.10+ 和 Vivado 2025.2。第一条命令只需 Python 标准库。建议短路径。

~~~sh
python modules/vision/vivado/vga60/verify.py
python handoff/prepare_ip.py
vivado -mode batch -source modules/vision/vivado/vga60/build.tcl
~~~

重建复用 optimized_xyz 的 markers 和 geometry IP，输出在 build/release。实测版本由增量实现生成，整理后的全量重建入口未再次综合。[接口说明](../../../../contracts/vga60_capture.md)记录了与原版的差异。

实测 xc7z015clg485-2，位流 SHA256 为 4300e758316a2f1bb88feb89e8d69a919d62105050035181ccd691dbfd24f02f。建立余量 +0.573 ns，保持余量 +0.010 ns，56110 条网络完成布线，路由错误 0。LUT 27676，FF 30964，DSP 64，BRAM36 等效 64.5。仍有非专用 PCLK 布线、输入延时约束不完整、旧按键和重复时钟警告。板端脚本统一 LF 后重新生成校验清单，bit 与 HWH 保持实测版本。

[仿真](tests/)覆盖门控与连续 PCLK，各比对 1228800 像素，包含两眼启动错位和 700 µs 背压。停钟时尾像素依赖下一次 PCLK。控制仿真验证缓冲租约、错误排空和诊断寄存器。
