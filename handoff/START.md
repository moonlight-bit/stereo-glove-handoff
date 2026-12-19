# 视觉交接指南

> 当前 640×480 自动曝光版从[双指动捕启动指南](../integration/VGA60_PCLK.md)进入。下文保留给 640×720 历史部署。两套位流、驱动和标定不可交叉使用。

## 确认版本

仓库中 V 指 modules/vision/vivado/optimized_xyz，S 指 V/software/marker_ingress_v2。上游 export 内的同名旧 bit 不可和本次 HWH 混用。历史文件《双目识别_续接记录》仅追踪到像素配对修正阶段。之后已采集双目图、标定、测试测距、三色板和单指跟踪。本次交接未重新连接开发板，板上是否运行服务及当前文件是否和 PC 完全同步未知。

- 目标器件 xc7z015clg485-2，Vivado 2025.2。handoff/overlay 内同名 bit/HWH 是本机 12 月 17 日像素配对版。bit SHA256 为 9ce3563dc747ce88cc51a7da9f868fed5c68758d32971df9d40131201db29bf4。报告 WNS +0.517 ns、WHS +0.054 ns。保留检查未约束路径和相机时钟的任务。
- 重建先从仓库根目录执行 `python handoff/prepare_ip.py`，再在 Vivado 环境运行 `vivado -mode batch -source modules/vision/vivado/optimized_xyz/build_optimized.tcl`。输出在 V/output/release。旧 prepare_release.py 校验上游冻结版，修改过的 TCL/RTL 无法通过旧清单。新的脚本只校验并解包两份冻结 IP。交接时未重新综合。
- 保留两段原始 RGB565 数据及逐帧 JSON，未重复打包 tar。glove_analysis 下运行 `python replay.py`。compare_stickers.py 会重写 replayed.json，建议在分支上操作。handoff 下的手部截图和 JSON 是实验记录，不作为运动真值。

## 开发板

1. 原环境为 PynqLinux 2.4、Python 3.6.5。网线直连，板端 192.168.137.99，电脑有线口可用 192.168.137.100/24。凭据向组内单独索取。先检查 ping、SSH、uptime 和下列状态，避免重复启动。如果服务正在运行，优先直接看网页。
```sh
ps -ef | grep -E '[c]alibration_web|[r]un_direct_board|[r]un_markers_board|[r]un_stereo_hdmi'
cd /home/xilinx/overlays/pl_stereo_hdmi/diagnostic_pixel_pair_20261217
ls -la
sha256sum *.bit *.hwh
```
2. 这套驱动直接用 /dev/mem 和预留 DDR。先确认板型、内存保留及相机连接。重启后需核对 PL 时钟、匹配的 overlay 和相机初始化。查阅 [寄存器说明](../modules/vision/vivado/optimized_xyz/DIAGNOSTIC_MAP.md) 和历史记录。不要在采集中热切换 FCLK、重刷 PL 或启动第二个读者。来源不明的寄存器值不能直接照抄。服务本身不下载 overlay。出现采集超时保留现场，先检查驱动和帧租约，正常停止后才重新初始化。
3. 已初始化且采集空闲时，按以下结构准备一个独立目录，保留板上现有部署。复制 V/software 整个目录到工作目录下的 software，复制 handoff/calibration/stereo_38pairs_25mm.npz 和 handoff/overlay 下匹配的 bit/HWH 到工作目录根。确认板端能导入 pynq、numpy、cv2、PIL。运行前检查服务绑定地址。旧部署默认读相邻 compact_optimized_20261027/software 中的 glove_color_thresholds.json，交接版找不到时读随附 software 下的同名文件。以下命令从该工作目录执行。
```sh
sudo python3 software/marker_ingress_v2/read_stream_counters.py
# 确认 FIFO、行解析与 AXI 计数正常增长后再继续
cp software/marker_ingress_v2/pose.js .
sudo python3 software/marker_ingress_v2/calibration_web.py
```
4. 仅在可信局域网使用，页面没有登录保护。按 Ctrl+C 正常释放。若改前端，先运行 S/build_hand.py 再更新工作目录的 pose.js。采集标定对写到 /home/xilinx/stereo_calibration_pairs，短录像保存到工作目录。留意磁盘空间。

| 页面 | 用法 |
|---|---|
| http://192.168.137.99:8765/ | 棋盘格预览和采集 |
| http://192.168.137.99:8765/markers | 三色贴纸，纸板位姿要求三点间距离基本固定 |
| http://192.168.137.99:8765/markers#hand | 手部模型，选择对应模式 |
| http://192.168.137.99:8765/markers#hand?dual | 双指试验。食指从根到尖红绿蓝，中指蓝红绿。伸直略分开后校准 |
| /tracking-stats、/tracking、/dual、/pose | 在同一服务下查看识别统计、单指、双指和刚体输出 |

## 当前局限

- 10×7 格，9×6 内角点，25 mm 方格。打印 100% 并量校验尺。使用 stereo_38pairs_25mm.npz，保留的 41 个采集目录含额外拍摄，不代表全部用于拟合。更改双目相对位置、对焦或分辨率后应复核标定。移动整个支架时检查视场与世界坐标。卷尺只做过粗略检查。
- 约 8 mm 贴纸。单指实验主要水平摆放。三色刚体姿态、关节夹角与模型预设动作含义不同。跟踪仍有运动漏检、蓝点丢失和同色歧义。先录伸直、慢弯、快弯、短暂遮挡各一段，统计有效率、静态抖动和恢复耗时，避免以网页刷新率代替采集率。
- 传感器融合需统一采样时间、相机坐标、手背安装方向与单位。上游模块的历史帧率不代表当前界面表现。
