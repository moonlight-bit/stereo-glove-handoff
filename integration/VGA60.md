# ACZ7015 高速双目关节链路

当前自动曝光版本请看 [PCLK 双指动捕](VGA60_PCLK.md)。以下记录和命令保留给早期固定曝光位流。

本入口使用每眼 640×480、profile 5、RGB565 以及 [VGA60 实测位流](../modules/vision/vivado/vga60/README.md)。不修改旧的 640×720 overlay，不自动下载位流。两套标定文件、相机服务、驱动和预览程序不能交叉使用。一次只开一个相机进程。板端建议保留仓库的相对路径，在独立目录中运行。

## 本次实测

使用 55 对新拍的棋盘图，44 对拟合、11 对留出。双目重投影 RMS 0.372 px，基线 35.38 mm。留出图逐张计算，最差一张垂直残差 P95 为 0.743 px，棋盘跨度相对误差 P95 为 6.90%。快速角点检测在弱光下残差偏大，统一改用 SB 重检后重新拟合和评估。留出图没有参与参数拟合，但已用于比较检测流程。见[标定报告](../handoff/calibration/stereo_vga5.json)和[参数](../handoff/calibration/stereo_vga5.npz)。数据在固定支架、25 mm 格距假设下有效，无法证明手指角度准确度。

下表为板端实拍到 PC 的最后一次佩戴测试，使用低光模式和下方阈值，不写区域诊断文件。进入测试的条件是最近 16 个新源帧中双指同时有效至少 9 帧，准备 2 秒后连续计时。各阶段包含失败帧，分母为整个窗口的时长。标记为伸直和运动的是网页动作提示，手实际有移动。

| 窗口 | 收到新帧 | 双指完整帧 | 新帧/秒 | 双指有效帧/秒 | 最长无双指更新 |
|---|---:|---:|---:|---:|---:|
| 伸直 6 秒 | 374 | 66 | 62.33 | 11.00 | 3.93 s |
| 运动 10 秒 | 579 | 348 | 57.90 | 34.80 | 1.51 s |
| 合计 16 秒 | 953 | 414 | 59.56 | 25.88 | 3.93 s |
| 事后单看运动末 5 秒 | 276 | 275 | 55.20 | 55.00 | 0.045 s |

整段 16 秒源序号跳过 71 个，UDP 发送序号无丢失。末 5 秒中的 43 个源跳号说明双指持续有效时还存在处理压力。伸直提示段内，食指、中指有值时原始角度标准差为 8.15°、10.43°，滤波后为 6.32°、9.49°。此段有大幅移动和连续缺测，不能用作固定夹具的抖动数据。无测角仪真值，未做佩戴零位校正。实物测试完成后才加上 ARM NEON，尚未再测佩戴效果。详见[三轮统计](vga60_glove_results.json)，其中 entire_session_including_no_hand 包括摆手准备和收手后的空场。

## 实现

- PL 并行完成双目接收、帧拼接和 DDR 写入。PS 获得完整帧租约后，马上给 VDMA 安排下一个独立缓冲区。默认模式下 PL 从当前租约按 R、L 读取，完成 RGB565 解码、颜色分割、游程、连通域、面积和坐标累加，经 DMA 返回带帧号和时间戳的区域表。PS 在第二眼处理期间解析第一眼。实时路径不复制整幅图，不做全图补检。
- 低光模式加 --sparse-l。第二眼弱光下常把贴纸分碎，背景会耗尽 PL 的连通域标签，错误位 4 会使整眼区域表失效。此模式保留 PL 提取 R 的色块，PS 用 C++ 只检查同一租约 L 中的候选带，按实际有颜色的像素计算质心，排除大面积背景。搜索范围针对本机约 35 mm 基线和 8 mm 贴纸。此时只用配置文件的 R 阈值。没有任何一眼的有效观测时不输出对应手指角度。
- PS 仅对少量候选质心批量去畸变。按极线、视差、贴纸尺寸和指骨长度匹配，双指限制同一色块不能重复使用。用三维向量的叉积模和点积计算夹角。旧 geometry IP 固化了旧相机参数，故本版禁用其几何输出。详见 [匹配和单位](../modules/vision/vivado/vga60/runtime/MATCH.md)。
- 三点得到一根手指的一个夹角。单指从指根到指尖依次红绿蓝。双指食指红绿蓝，中指蓝红绿。手腕位姿、各指多个独立关节和曝光级 IMU 对齐未包含在本模式。
- 结束连续模式用 Ctrl+C，等待当前读者处理完并排空预启动帧。不要强杀后重启、在 DMA 活动中热加载或手工释放未知租约。若门控或 DMA 故障，保留现场排查。

## 运行顺序

先按 [板端说明](../modules/vision/vivado/vga60/README.md) 核对相机、预留 DDR、FCLK 和位流。启动检查若回退到 profile 3，先排查模式 5 的字节和行计数。不要把两档样本混用。然后按 [标定说明](../modules/vision/vivado/vga60/calibration/README.md) 采集本次拍摄条件下的新图对，检查同名 JSON 报告。将通过验证的 NPZ 和 JSON 一起放在板端仓库下的 handoff/calibration/。以下以 stereo_vga5.npz 为例。

在板上仓库根执行有限帧测试。regions 可在标定前运行，禁发角度。建议先在电脑启动下面的接收器，再运行带 host 的测试。将 PC_IP 替换为电脑实际有线地址。

~~~sh
sudo python3 integration/software/ps/vga_joints.py --mode regions --frames 600
sudo python3 integration/software/ps/vga_joints.py --mode dual --calibration handoff/calibration/stereo_vga5.npz --frames 1800 --host "$PC_IP" --preview-hand-port 47000
~~~

本机弱光复测先在电脑运行[双指复测网页](software/pc/VGA_LIVE.md)，浏览器打开 http://127.0.0.1:18765/ 。再在板端仓库根目录执行下列命令。编译只需首次或修改 C++ 后执行。正式演示可用 --frames 0 持续运行。纯视觉预览与真实传感器发送器二选一。

~~~sh
RT=modules/vision/vivado/vga60/runtime
g++ -std=c++11 -Wall -O3 -mcpu=cortex-a9 -mfpu=neon -fPIC -shared "$RT/sparse_l.cpp" -o "$RT/libglove_l.so"
g++ -std=c++11 -O3 -mcpu=cortex-a9 -mfpu=neon "$RT/check_votes.cpp" -o /tmp/check_glove_votes
/tmp/check_glove_votes
sudo python3 integration/software/ps/vga_joints.py --mode dual --calibration handoff/calibration/stereo_vga5.npz --thresholds handoff/calibration/glove_vga5.json --sparse-l --frames 3600 --host "$PC_IP" --preview-hand-port 47000
~~~

电脑端使用网页或下面的命令行监测器，二者不能同时占用 UDP 47001。网页只画本帧实际匹配的点，不占用相机。建议手背正对相机，近距离从相机一侧打光，保持贴纸在双目共同视场中。用 --trace-step 8 每八帧记一次区域表。挂接采集程序前先关闭同端口的接收器或同一相机的其他所有者。

电脑在仓库根运行。JSONL 文件要求不存在。计时从收到首个有效格式的数据包开始，测试时长应短于发送时长。

~~~sh
python integration/software/pc/vga_monitor.py --mode dual --port 47001 --seconds 20 --wait 60 --jsonl trial01.jsonl
~~~

- 只测食指或中指将两端的 dual 改成 index 或 middle。用 --thresholds 传入与 glove_color_thresholds.json 一致的完整分眼 HSV 配置。指定 --trace /dev/shm/run01.jsonl 可记录当帧两眼区域和角度，仅限短时诊断，记录开销也计入时间。
- 纯视觉演示用 --preview-hand-port 47000 直接发送 HAND v2，IMU 和腕部位置有效位都清零，缺失通道置零。诊断端口 47001 另发原始 degrees、平滑 filtered_degrees、三维点、图像坐标、源序号和 PL 时间戳。预览 HAND 按平滑角度 0–110° 临时映射到 0–4095。传感器模式沿用 board_stream 的角度合并和平滑。此次未连接传感器串口，尚未验证真实融合。
- 有真实传感器时去掉 --preview-hand-port，传感器正常接入、完成 IMU 标定后，另开终端运行下方命令。相机服务按帧原子更新 /dev/shm/joints.json，发送器逐指使用年龄不超过 50 ms 的视觉值，缺测或过期则回退到应变输入。计时起点是 PS 取得帧的时刻。不要把两个 HAND 发送器同时指向同一端口。

~~~sh
python3 integration/software/ps/board_stream.py --joint-json /dev/shm/joints.json --host "$PC_IP" --port 47000
~~~

## 帧率和稳定性

记录 unique_hz、complete_hz、源跳号和重复。complete_hz 在双指模式只统计两根手指同时有效的新帧。PC 同时检查 fresh_hz、complete_hz、seq_missing、source_missing 和 complete_max_gap_ms。静止段单独记录各指标准差，运动段记录丢失与恢复。板上 lease_to_output 从获得 DDR 租约到发布，含可选日志，不含曝光、帧传输到 DDR、网络或屏幕刷新。

### 可复现的板上负载测试

在无其他相机进程时运行。两项均绕开实物标定，仅用于测算力。测试程序不更新正式关节文件，使用不同端口。传入 --test-host 时需确认 PC 的测试端口 47910、47911 空闲。

~~~sh
sudo python3 integration/tests/vga_load_probe.py --mode dual --frames 1000 --test-host "$PC_IP"
sudo python3 integration/tests/vga_pixel_probe.py --frames 3000 --test-host "$PC_IP"
~~~

第一项在双眼 PL 输出后替换为模拟区域。第二项在刚取得的专用测试帧中覆盖两小块 RGB565 像素，保留其余背景，用合成针孔模型检验 PL、PS、UDP。投影圆心已取整，误差相对离散测试目标计算。测试端口 47910 可用 vga_monitor.py 接收，47911 为测试用 HAND 二进制包。两轮记录见 [像素压测](vga60_pixel_results.json)，不用于估计佩戴识别率或实际精度。

低光模式另有负载对照。在本机已标定的相机模型下，按一次真实观测的像素坐标取整，在两个 226×200 的矩形内注入直径约 30 px 的测试色块。此脚本仍需独占板卡，发往独立测试端口。编译标量版时在上述共享库命令增加 -DSCALAR_SCAN，复测后重编 NEON 版。不要在运行过程中替换库。

~~~sh
sudo python3 integration/tests/vga_sparse_probe.py --frames 420 --test-host "$PC_IP"
~~~

| 板端 ARM 实现 | 双指完整 | 注入耗时中位数 | 注入完到发包 P50 / P95 / P99 | 包含注入的测试吞吐 |
|---|---:|---:|---:|---:|
| 标量 | 420/420 | 4.442 ms | 14.584 / 16.141 / 16.823 ms | 42.68 Hz |
| NEON | 420/420 | 4.444 ms | 12.414 / 13.642 / 14.432 ms | 42.70 Hz |

板端逐值比较了三个通道各 65,536 种 RGB565 输入，投票一致。测试写入额外占用 DDR 和 PS 时间，两轮均跳过 209 个源帧。注入完成到发包的计时含 PL 和 PS 计算，不含相机曝光、入 DDR 及注入，不能把其倒数当作实物 FPS。各色块只覆盖 40×40 的另一种试验会受框外背景干扰，原始两轮仅 1/420、3/420 完整，故这里固定使用含黑色边缘的整块测试图案，实际现场需要控制背景。

~~~sh
python -m unittest discover -s integration/tests
python -m unittest discover -s modules/vision/vivado/vga60/runtime
python -m unittest discover -s modules/vision/vivado/vga60/calibration
python modules/vision/vivado/vga60/verify.py
~~~

其中三个原生补检测试依赖当前平台编译的 libglove_l.so，缺少共享库时跳过。PC 端可在仓库根用 g++ -std=c++11 -O3 -fPIC -shared modules/vision/vivado/vga60/runtime/sparse_l.cpp -o modules/vision/vivado/vga60/runtime/libglove_l.so 编译。Windows 生成的库不能复制给板端。
