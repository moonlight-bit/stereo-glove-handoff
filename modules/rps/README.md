# 先手猜拳 · J6 单手对战

用一只裸手对战屏幕机械手。ACZ7015 上的双目相机采集、识别、锁定、判局和网页服务都在板端运行。电脑只负责浏览器显示、声音和控制。无需贴纸、应变片、实体机械手或外接 HDMI 显示器。

## 直接玩

1. 在直连电脑打开 [先手猜拳](http://192.168.137.99:18769/)。右上角确认 J6 在线。左侧是右眼预览，识别同时使用两眼。
2. 在画面中央偏上握拳，拳头正对镜头。拳头宽度约占预览的四成，伸掌时尽量看全五指。避免袖口或桌面和手连成一片。
3. 点「开始对战」或按空格。倒计时 3 秒期间保持握拳，出现「出拳」立即出招。石头保持拳头，剪刀张开食指和中指，布尽量展开五指。**一直保持到出现胜负**，只需约 1.5 秒。看到机器出手时先别收手。
4. 「慢放复盘」以四分之一速回看，暂停后可拖动查看锁定帧。可开启音效。下一轮会清空上一局预览。页面刷新不清除板端计分。

## 本机已部署环境

已验证目录是板上的 `/home/xilinx/pmj6/field1` 和同级的 `rps04`。板卡固定地址 192.168.137.99，电脑 192.168.137.100。已运行时直接打开网页，无需再启动。服务启动参数为 3600 秒，关闭网页不会关闭采集。

板卡断电后先按下面的冷启动步骤恢复 J6。**同一次上电已通过 READY 5 且采集空闲时跳过 boot.py**。板端从 field1 执行应用，保留终端直至正常退出。

```sh
cd /home/xilinx/pmj6/field1
sudo env OPENBLAS_NUM_THREADS=1 python3 -Bu ../rps04/arena.py --host 192.168.137.99 --peer 192.168.137.100 --log ../rps04/rounds.jsonl --seconds 3600
```

提前结束时在直连电脑的 PowerShell 执行以下命令。等待板端输出 STOPPED 且正常退出，再开始其他采集任务。

```powershell
$site = 'http://192.168.137.99:18769'
Invoke-RestMethod -Method Post -Uri "$site/stop" -Headers @{Origin=$site}
```

## 从独立包复现

在完整代码库根目录使用 Python 3.10+ 运行 `python -B modules/rps/stage_rps.py J6-RPS.zip`。可选 `--model path/to/model.npz` 显式带上个人模板。工具复用已有 J6 发布校验逻辑并检查压缩包完整性。默认不收录模板、现场拍摄图像、SSH 工具或凭据。新建输出路径，不覆盖已有文件。

将包解压到板卡新的目录。对战只需要 field1、modules/rps 及模型。以下命令从解压目录执行，要求原有 PYNQ 镜像、双路 OV5640、J6 保留内存配置及开发工具。现场环境为 Cortex-A9、Python 3.6、NumPy 1.13、OpenCV 3.2 和 GCC。不能把普通 PCLK 版本的驱动或其他位流的 HWH 与这版混用。

```sh
sha256sum -c SHA256SUMS
gcc -O3 -Wall -shared -fPIC -mcpu=cortex-a9 -mfpu=neon modules/rps/extract.c -o modules/rps/extract.so
cd field1
```

**仅在确实冷启动且尚未加载位流时执行一次**。原版 boot.py 会等待系统启动满约 80 秒，再校验环境和双目输入。看到 `READY 5; VDMA halted` 后才进行采集。出现 DMA、FIFO 故障或已有其他位流运行时，不要在运行中重载。请先按原板卡故障恢复流程处理。

```sh
(cd board && sudo python3 -Bu boot.py)
```

确认 modules/rps/model.npz 就绪。没有模板时先进行下节校准。在 field1 下执行以下命令。短测与对战按顺序运行，不能同时运行。使用局域网直连，不要把该地址暴露到公网。

```sh
sudo env OPENBLAS_NUM_THREADS=1 python3 -Bu ../modules/rps/benchmark.py --frames 480
sudo env OPENBLAS_NUM_THREADS=1 python3 -Bu ../modules/rps/arena.py --host 192.168.137.99 --peer 192.168.137.100 --log ../modules/rps/rounds.jsonl --seconds 3600
```

## 换人或换机位后校准

建议保持机位、桌面和光照固定。先结束对战，板端在 field1 下运行采样发送端。与对战使用同一相机独占锁。发送端只等约 40 秒连接，启动后及时运行电脑端。

```sh
gcc -Wall -O3 -fPIC -shared -mcpu=cortex-a9 -mfpu=neon ../modules/barehand/sample.c -o ../modules/barehand/sample.so
sudo env OPENBLAS_NUM_THREADS=1 python3 -Bu ../modules/barehand/sender.py --step 2 --seconds 600
```

电脑需要 Python 3.10+、NumPy、opencv-python。在解压目录执行 `python -B modules/rps/enroll.py --out take01`。输出目录必须是新目录。打开 [本机校准页](http://127.0.0.1:18768/)，先把手移走，按提示完成 12 次出拳，约 35 秒。上下翻转只改变预览。样本保存在电脑上，避免放进版本库。

```sh
python -B modules/rps/learn.py take01/take.npz my-model.npz
python -B modules/rps/audit.py take01/take.npz my-model.npz
python -B modules/rps/arena.py --offline take01/take.npz --model my-model.npz
```

前九轮每类三次，取每轮动作提示后 0.93–1.52 秒的稳定段。若某轮漏做，可对 learn.py 使用 `--skip 1` 等从 1 开始的轮号，每类至少保留两次。最后三轮不参加模板拟合。学到的模板只适用相近姿态和场景。将生成的模型放入板端应用目录，或用 `--model` 指定它。离线界面使用本机 127.0.0.1:18769 循环演练，只能测试界面，按原始提示时刻复核请用 audit.py。

## 识别与判分

- PL 沿用已验证的 J6 摄像头采集、合帧和 DDR 写入，保留 profile 5 自动曝光。BHN1 实验位流在两次冷启动测试中于第 6,306 像素停住，本版没有启用它。猜拳分类在 PS 上运行，没有使用手部关键点网络、深度重建或 PL 神经网络。
- ARM 用 NEON 对每眼 640×480 的 RGB565 图像每四行四列取一点，得到 160×120，进一步汇聚为 80×60 分割图。两眼各自平滑、按亮度和色度筛选、做形态学开闭运算。下方五分之一对红色色度要求更高，以减少桌面干扰。
- 每眼从主轮廓提取 20×16 占用图和五个几何量，共 325 维。训练时补充 ±16°、±32° 旋转轮廓。两眼分别取各类最近模板的平方距离，再融合判断。单眼可见时要求更大类别间隔，两眼严重分歧时拒判。分数是模板区分度。
- 以相机时间戳为准，倒计时结束为 0 ms。末段准备期检查稳定握拳。锁定要求最近六帧内、95 ms 内至少四个一致判断，出现不同的有效类别或跳帧就重新积累。剪刀和布最早 +90 ms 锁定，石头最早 +850 ms，避免把准备动作当作出招。截止 +1070 ms，锁定后永不改拳。
- 玩家最终手势单独在 +1120 到 +1510 ms 的区间投票，至少 12 个有效判断，其中至少 75% 一致。无效、平局和两方胜局独立计算。玩家可以赢。口令到锁定包含人为等待、响应和策略，不能作为相机到屏幕延迟或提前预测时间。

## 实测记录

2026-12-26，ACZ7015，原 J6。同一人同一场景。个人模板由 2,226 对样本生成，第一轮未出拳，拟合使用第 2–9 轮。第 10–12 轮稳定段 114/114 帧符合提示。这些是三次动作的相关帧，开发中看过这些结果。桌面数据上的 C 路径与 Python 参考路径在这批样本的分割、标签上完全一致。

首版对战开启预览后 11 局都无效。优化分割分辨率、模板角度、距离计算与锁定逻辑后，新版前三次由玩家另行报告顺序。下表的时间都从板端口令起算。

| 局 | 玩家自报 | 机器锁定 | 锁定帧 | 锁定时间 | 处理对/秒 | 跳帧 |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| 1 | 石头 | 布 | 101604 | 850.1 ms | 64.15 | 0 |
| 2 | 剪刀 | 石头 | 101971 | 101.9 ms | 64.15 | 0 |
| 3 | 布 | 剪刀 | 102412 | 179.9 ms | 64.15 | 0 |

第二局口令前就有剪刀，第三局从首次稳定候选到锁定约 46.8 ms。不能据此推断机器预知手势。统计至新版第 13 局，机器 7 胜、玩家 0 胜、1 平、5 局无效，局内 62.82–64.15 对/秒，累计缺 7 对。第 4–13 局是自由试玩，未逐局核对真实手势。浏览器约 16 张预览图/秒，状态刷新独立于识别。有效判局率和识别吞吐量应分开评价。

## 验证与源码

在电脑执行 `python -m unittest discover -s modules/rps -p test_rps.py`。设置环境变量 RPS_NATIVE 指向本机用 extract.c 编译的动态库即可一并验证原生实现。对战协议和复盘字段见 [rps.live.v1](../../contracts/rps_live.md)。在独立包根目录阅读时请打开 contracts/rps_live.md。

现场 J6 位流 SHA-256 前缀为 `715c2c22`，HWH 为 `d81451b2`，特化驱动为 `40e80e56`，本地个人模板为 `66115260`。完整发布包内有 SHA256SUMS。
