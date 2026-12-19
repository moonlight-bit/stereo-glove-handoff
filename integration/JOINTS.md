# 手指关节角度接入

每眼 640×480 的高速版本见 [自动曝光双指动捕](VGA60_PCLK.md)和[早期固定曝光版](VGA60.md)。下文命令仅用于每眼 640×720 的旧版。

板卡测试使用 handoff/overlay 像素配对版，按 handoff/START.md 核对 DDR、位流和相机初始化。相机仅允许一个读取进程。停止网页采集后，在仓库根目录运行。

~~~sh
sudo python3 integration/software/ps/pl_wrist.py --mode index --frames 600
sudo python3 integration/software/ps/pl_wrist.py --mode index --rescue --frames 600
sudo python3 integration/software/ps/pl_wrist.py --mode dual --frames 0
# 另一终端，需连接 IMU、应变串口，设置真实 PC 地址
python3 integration/software/ps/board_stream.py --joint-json /dev/shm/joints.json --host "$PC_IP"
~~~

单指 index 或 middle 使用从指根到指尖红绿蓝，绿色在关节上。dual 使用食指红绿蓝、中指蓝红绿。角度取相邻三维线段夹角，伸直为 0 度，任一段短于 8 mm 拒绝。仅单指允许 --rescue，失败时在同一帧做图像补检，增加 PS 负担。关闭补检时 PS 只处理 PL 区域表。三色腕标模式另见 PL_WRIST.md。

/dev/shm/joints.json 保留原始 degrees 和源序号。HAND v2 沿用单指单通道，将 0 到 110 度暂映射为 0 到 4095，沿用发送器平滑。未做佩戴零位标定。缺测或超过板端读取起点 50 ms 时回退该指的应变通道。预览模式没有真实的食指应变，回退值为零。视觉不替代 IMU。双指 valid_hz 包含单指部分有效帧，不能作双指完整有效率。

PC 上 python -m unittest discover -s integration/tests 验证单指两段 144 帧、UDP 编解码及过期回退。区域路径 92 帧，补检 110 帧。无角度真值。每眼 640×720 的源频率约 30 Hz，不能达成 60 Hz。

## 本次 ACZ7015 实测

板端 /home/xilinx/joint_test_efe7727。测试时加载匹配的像素配对版 bit/HWH。两眼 720 行、1280 PCLK/行。未连接默认应变串口，未验证实物 UDP 联动。以下均为无有效角度输出场景，末帧单指 missing_0_red，双指 waiting。

|参数|帧数|去重 Hz|跳帧|重复|
|---|---:|---:|---:|---:|
|--mode index --frames 600|600|29.89|1|0|
|--mode dual --frames 120|120|29.69|0|0|
|--mode index --rescue --frames 120|120|6.51|424|0|

板上已有区域表按记录时间回放，计时仅覆盖 JointDetector，不含实际采集、PL 和传输。glove_1791265850991 有效 20/72，P50/P95 为 3.22/5.79 ms。glove_1791266452901 有效 72/72，2.81/4.31 ms。额外的 glove_1791267693168 按单指模式 0/72，16.84/17.12 ms，场景未确认。持续缺点不宜逐帧启用全图补检，超过 50 ms 的结果会过期。
