# PianoMotion 双指教学与双手四指实验

**[最新进度、下一轮任务和验收记录](NEXT.md)** · 已下单钢琴桌垫。原 A4 四指练习已完成，下一轮优先验证 C3–C5 的两端和弦以及实物触纸。

**新版入口** · [《欢乐颂》五指示范、双音跟练和曲谱导入](MUSIC.md) · [双手与多指上板验证单](MULTIHAND.md) · [离线编谱页](score_editor.html)

**双手四指实验** · [J6 验证和手套编码](FOUR.md) · [25 键与双目工作距离实测](WIDE.md) · [成品钢琴垫仿真与回放](MAT.md) · [桌垫试贴样张](output/pdf/PianoMotion-Mat-A4.pdf)

远景版已在 J6 完成示范、轨迹回放与双指实弹，详见 [版本记录](MUSIC.md)。以下单音版板测数据供历史对照。部署时请在独立目录整体更新并重新编译。

[设计与交接文档](../../handoff/PIANO_MOTION_PROJECT.md) · [视觉基线](../../integration/VGA60_PCLK.md) · [输入协议](../../contracts/vga60_joints.md) · [打印练习纸](output/pdf/PianoMotion-A4.pdf)

目标板为 ACZ7015。第一轮已在板上用合成数据跑通 C4（食指）→ D4（中指）→ C4（食指）。音名和手指同时正确才前进。逐音练习已增加 [J6 联合位流、屏幕标定和实时教学入口](J6.md)，暂未接声音或计时打分。原教学画面中的两只手分别表示示范和练习者，该入口观测一只手的两根手指。左右手各两指请用独立的四指实验入口。

![J6 共用键盘上的示范手和跟随手，RGB565 模拟演示](preview/concert.png)

金色半透明手标出目标音和指法。青色机械手上的青色数字分别跟随两枚指腹标记，2 代表食指，3 代表中指。掌部和其余手指由模型推断。[同屏版说明与实测范围](CONCERT.md)列出模型来源、离线资源生成和 J6 验证方式。旧的[分屏示例](preview/keyboard.png)保留用于对照。

## 新版纸键使用方法

1. 使用本版 PDF 按 A4 纵向、实际大小打印。先量 100 mm 标尺，再量 A–B 总宽和 A–D 键深。以靠近演奏者的 A 为左下角，白键灰线是建议落点。六个圆环旁的字母 A 至 F 供定位校验，音名以 C4 至 B4 为准。
2. 先练上方的 C4 → D4 → C4。七个白键前部全宽，后部避开两黑、三黑两组短键。曲谱与评估 CSV 也接受 `C#4`、`D#4`、`F#4`、`G#4`、`A#4`。黑键按纸面投影判定，和白键使用相同的触纸高度。触到键缝或黑键边缘的保护区后，先抬起再按，横向滑入不触发。
3. 使用[新版键形定义](key_layout.py)重新编译 C++ 库，并按下文重新定位和标定。旧版纯白键纸没有印出黑键区域，不能和新版判键混用。键盘外框和 A–F 六点坐标保持不变。白键节距 24 mm，黑键宽 13.5 mm、长 72 mm，按实测宽深分别缩放。

如要重绘练习纸，在开发电脑上安装 ReportLab 并运行 `python paper.py`。默认字体为 Windows 微软雅黑，可用环境变量 `PIANO_CJK` 指定兼容的中文 TrueType 字体。板端运行无需 ReportLab。

**历史实测范围**　下文 ARM 数据来自[旧版七白键](preview/arm-wrong_finger.png)。该版在 ACZ7015 上连续 60 秒合成回放，处理了 3,840 条 64 Hz 输入，按时绘制 3,600 帧 1280×720 RGB565 画面。联合位流和实物纸键的早期测试另见 [J6 记录](J6.md)。同屏版数据单独列在 [CONCERT.md](CONCERT.md)。

## 复现板上测试

使用普通用户。测试只访问本目录，无需 PYNQ、相机、网络、MuJoCo 或管理员权限。板上已验证 g++ 7.3、Python 3.6、NumPy、OpenCV 和 Pillow。绘图需要 DejaVu Sans。先进入本模块所在目录。独立测试包预置了由原始 JS 导出的 build/refs.jsonl。如果直接从 Git 检出，可在有 Node 的电脑上从本目录运行 `node reference.cjs > build/refs.jsonl` 后带到板上，先创建 build 目录。Linux 完整仓库中有 Node 时 make test 也会生成缺少的参考文件。

```sh
make test
python3 -B fixtures.py
python3 -B piano.py --replay build/demo.jsonl --calibration build/keys.demo.json
python3 -B practice.py --cycles 16 --save-last build/last.png
python3 -B evaluate.py build/demo.jsonl build/keys.demo.json build/truth.demo.csv --tolerance-ms 50
python3 -B benchmark.py
```

同屏版共有 44 项测试，包括局部绘制与整帧重画的 72 种像素对照。每轮 240 条模拟输入，正确、错指、错键、正确、正确五次落键，进度 3/3。评估程序检查五次实际落键，包含两次教学失误。benchmark.py 在 build 下生成 correct、wrong_finger、wrong_key 和 untracked 四张 PNG。练习程序默认跑四轮。最后一张图在计时结束后保存。可在开发电脑上用 Python 3.8+ 和 Node 执行 `python stage.py build/PianoMotion-ARM.zip`，生成含 JS 参考值的独立源码测试包，拒绝覆盖已有文件。

Windows 本地复测使用 MinGW、Node 和含 NumPy、OpenCV、Pillow 的 Python。用以下 PowerShell 命令替代 make test。后续把 python3 改成对应的 python。

```powershell
New-Item -ItemType Directory -Force -Path build | Out-Null
g++.exe -std=c++11 -O2 -Wall -Wextra -pedantic -shared -static '-Wl,--export-all-symbols' core.cpp hand565.cpp -o build/piano.dll
node.exe reference.cjs | Set-Content -Encoding ascii build/refs.jsonl
python -B -m unittest -v test_piano test_paper test_screen test_music
```

## 已验证的边界

2026-12-19 检查到 origin/main 与交接基线同为 `f962194b`。保留 PCLK 120 MHz、自动曝光与自动增益、档位 5、每眼 640×480，合帧顺序 R、L。使用 [pclk 校验清单](../vision/vivado/vga60/pclk/verified.json) 的 bit `fb41121a`、HWH `54aa9e0c`、[双目标定和颜色阈值](../../handoff/calibration/) 中的 stereo_vga5.npz 与 glove_pclk5.json，配套 [vga_joints.py](../../integration/software/ps/vga_joints.py)。本分支保留位流和标定，另增加 J6 采集与发布路径。已通过仓库的 verify.py 与 verify_pclk_motion.py，属于历史记录复核。

- [reference.cjs](reference.cjs) 从仓库的 hand_math.js 和 hand_view.js 获取参考。板上 C++ 对照 128 组姿态各 21 点，最大位置差 1.42×10⁻¹⁴ mm，投影差 1.14×10⁻¹³。该差值只度量数学移植的一致性。
- 两轮原有关节 JSONL 与仓库测试窗口按发送号、源帧号对齐。A 轮 990/1010 帧双指完整，B 轮 1023/1026。程序按有效指读取，23 帧仅中指可用。历史记录没有纸键真值，未用于测量触键准确率。原始采集数据不随测试包分发。
- [benchmark.py](benchmark.py) 在 ARM 普通用户临时目录中顺序运行新旧绘图，给两版相同的合成输入。各丢弃前四帧，再记录 180 次。固定界面的动作测试只改变角度，切换测试循环四种反馈。旧版缓存示范手，新版逐帧重画可见的两只手。以下为未限速的分项用时，单位毫秒，不含截图、初始化和显示搬运。

| ARM 软件路径 | 次数 | 均值 | P95 | 最大 |
| --- | ---: | ---: | ---: | ---: |
| 两指状态更新、教学判断及一次 FK | 1200 | 1.308 | 1.358 | 1.996 |
| Pillow 连续动作 | 180 | 14.514 | 14.717 | 15.571 |
| RGB565 连续动作 | 180 | 2.879 | 2.938 | 3.058 |
| Pillow 切换提示 | 180 | 83.405 | 86.758 | 88.981 |
| RGB565 切换提示 | 180 | 4.831 | 5.781 | 6.102 |

旧版分屏准备耗时 815 ms。同屏版 [display565.py](display565.py) 启动时准备常用示范姿势与按键反馈，[hand565.cpp](hand565.cpp) 合成人手图层，按扫描行恢复和复制受影响的区域。输出数组由下一帧复用，异步交给显示模块前需要独立的缓冲所有权。

[practice.py](practice.py) 在同一线程中按两个时钟分别调度输入和绘制，处理每条模拟观测，过载时跳过过期绘图时隙。60 秒回放使用 16 轮练习，每轮刻意安排 15 帧单指缺失。3,840 条中 3,600 条双指完整。单独统计绘图时隙，3,600 个时隙均消费了更新的输入，跳过 0，超期 0。新输入可能产生相同画面。解码和更新 P95 为 1.252 ms，绘图 P95 为 3.501 ms，从计划绘制时刻至内存画面就绪 P95 为 4.427 ms，最长 13.867 ms。超期定义为用时超过一个 60 Hz 周期。未测相机曝光、视觉并发、视频扫描输出和接触至显示延迟。

## 板卡与恢复

- `python3 -B observe.py --seconds 2` 以普通用户只读查看本次 Linux 启动 ID、启动时长、FPGA 管理器状态和关节文件是否更新。退出码 0 表示至少两条有效格式的新消息，2 表示未观测到连续发布。即使没有手也可能有新消息，both_reported 单独统计。operating 不能证明正确位流、两路摄像头或 DMA 已就绪。
- SSH 可用时优先只重启应用。受控相机程序正常收尾后检查 DMA 已停止。确实需要时可远程重启 Linux，重新连接后核对启动 ID 变化、运行时间和应用状态。软件重启不能保证相机掉电复位。本轮未实际重启、未改开机项，未开启看门狗。
- 没有确认冷启动、出现 DMA 停止失败或 FIFO 溢出时，保留日志，避免热加载、强制写寄存器和重复启动相机。系统失联且无独立控制通道时需要可控电源或现场断电。只有满足冷启动条件时才按[基线启动流程](../../integration/VGA60_PCLK.md)运行一次 boot.py，核对 READY 5 和 VDMA halted。一次只启动一个相机读取程序。
- 视觉进程运行后，可单独执行 `python3 -B observe.py --seconds 30 --record build/take01.jsonl`。只读 /dev/shm/joints.json，拒绝覆盖已有记录。日志含状态、三维点、角度与源编号，保留缺测。轮询可能跳过源帧。源进程重启后重开录制和判键会话。

## 下一次实物验证

1. A4 纵向 100% 打印，核对 100 mm 标尺和键盘总宽、深度。标称 168×120 mm。平铺固定，保持 A 在画面左下、D 在左上。建议先试 48～52 cm，让两眼都看到全部圆环，确认贴纸尺寸仍适合原检测器。拍一对同帧、无遮挡、未经裁切或缩放的 640×480 原图，按硬件 R、L 分开。相机相对位置或焦距改变后先复核双目标定。
2. 电脑上用 OpenCV 运行下方 locate.py。四角 A、B、C、D 拟合刚体变换。E、F 用于识别布局和检验残差，不参与刚体拟合。原点为左近角，X 向右、Y 向远、Z 向上。离线流程中键盘移动后重做定位。使用橙贴的 J6 同屏练习支持[移开手后自动重定位](CONCERT.md#挪纸和遮挡)。只有真实打印、测过实际尺寸和真实双目图才使用 --measured。请把命令中的 168 和 120 换成实测值。
3. 按近端到远端给食指贴红绿蓝、中指贴蓝红绿。按板卡与恢复一节录制四段单独的静止样本，放在 build/takes 下，分别命名 index_touch.jsonl、index_hover.jsonl、middle_touch.jsonl、middle_hover.jsonl。每指每状态至少 10 个独立源帧。建议多次落指，覆盖不同键位和姿态。--forward 的两个参数为食指、中指末端贴纸沿指方向至指腹的偏移毫米数，需要实测。示例使用 shell 变量。
4. [calibrate.py](calibrate.py) 以触纸高度中位数为零，检查轻触 P95 和悬空 P05 的间距，据此分别设置按下和抬起阈值。默认键缝余量 2 mm、超时 80 ms、平面残差上限和触悬分离下限各 3 mm，均为初始参数。若分布重叠则先检查佩戴和重建。禁止将模拟数据标为 measured。
5. 用新录制的 take01 做离线检查。在线试验需视觉进程已在发布。练习程序只读同板最近 50 ms 的消息，拒绝合成标定。原始事件层可在另一指缺失时处理有效指，逐音教学层在双指不全时暂停，重获后要求两指先抬起。两指同时落下不推进单音曲谱。

```sh
python3 -B locate.py R.png L.png build/sheet.json --width 168 --depth 120 --measured
python3 -B calibrate.py build/sheet.json build/keys.real.json --takes build/takes --forward "$INDEX_MM" "$MIDDLE_MM"
python3 -B piano.py --replay build/take01.jsonl --calibration build/keys.real.json
python3 -B practice.py --live-seconds 30 --calibration build/keys.real.json --save-last build/live.png
```

### 定位测试条件

[locate.py](locate.py) 在两个原图上做多尺度圆环与十字匹配，复用 SparseGeometry 的 R、L 校正和三角重建。在安装 Poppler、NumPy 和 OpenCV 的电脑上可执行以下命令。

```sh
pdftoppm -png -r 92 -singlefile output/pdf/PianoMotion-A4.pdf build/sheet
python check_sheet.py build/sheet.png
```

程序用已有相机参数投影新版练习纸并加入模糊和亮度噪声。92 与 184 dpi 下，45、47、49、50、51、54、57、60 cm 各一种姿态均通过。两轮最差检查点残差约 2.35 mm。模拟 38 和 40 cm 时边角出画被拒绝。左右眼互换、纸面倒置和检查点人为偏移也被拒绝。投影与重建使用同一标定，无法据此估计实物精度或真实光照下的识别率。

### 实物真值对照

标定和验收录制分开。建议每键每指至少 10 次单击，另测悬空扫过、按住、相邻交替、同键换指、双指同时落下及遮挡恢复。侧拍视频或触点提供独立时刻，视频标注手指。先固定时钟偏移和匹配容差。用按时间排列的 CSV，列名为 `time_ms,note,finger`。以下 50 ms 为示例，与判键阈值无关。

```sh
python3 -B evaluate.py build/take01.jsonl build/keys.real.json truth.csv --tolerance-ms 50 --offset-ms 0
```

[evaluate.py](evaluate.py) 将 offset 加到真值时间，以首条有效消息的 PL 时间为零。按时间单调一对一匹配，先最大化匹配数，再最小化绝对时间差之和，不以音名或指号挑选配对。相同时刻的音按记录顺序，标为 simultaneous，须单独复核。extra、missed 表示误触和漏检。匹配内另报错键、错指、二者皆错。严格精确率和召回率用完全正确次数分别除以实际检出数和真值数。缺少分母记 null。both_fraction 是两指均有效的消息数除以首次至末次间的源帧数，包含帧号跳过的缺口。每份文件只包含一次视觉发布会话。

如果悬空和触纸仍无法分离，或独立测试未达到 95% 目标，再评估触点或 MIDI 琴键。

## HDMI 联合版本

详见 [J6 上板步骤与数据路径](J6.md)。原视觉位流及 AB30 仍可独立使用。显示与动捕并行时应使用专用联合包，不得同时运行两套位流的初始化脚本。
