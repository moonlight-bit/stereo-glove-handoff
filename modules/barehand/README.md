# J6 裸手双目实验

新增 [BHN1 实验位流](pl/README.md)，在 PL 上直接推理手部候选区域。下文描述保留的原 J6 和 PC 关键点基线。

基于 `feature/piano-j6` 的 `02b81d8`，独立入口在 `modules/barehand`。使用原 J6 位流和 VGA 双目标定。无需手套、色标或应变片，尚未接入钢琴触键事件。请同时看每秒处理的双目对数、几何检查通过率和指尖完整率。

## 2026-12-25 单手实测

每眼 320×240，CPU 推理，每眼最多两只手，三组模型轮流处理帧对，每组两眼并行，每个检测器 2 个 CPU 线程。开启双向光流细化和约 9 Hz 骨架预览。用户确认本轮只用一只手。下表用原始 16 秒实测完成时间统计，最后两列来自后续回放复核。

| 阶段 | 帧对 | 处理对/秒 | 至少一手配对帧/秒 | 五指直接三维齐全帧/秒，去重后 | 五指含短时估计帧/秒 |
|---|---:|---:|---:|---:|---:|
| 静止 5 s | 320 | 64.18 | 64.18 | 42.25 | 63.38 |
| 平移 5 s | 321 | 64.11 | 64.11 | 27.05 | 50.09 |
| 模拟弹奏 6 s | 384 | 63.99 | 63.49 | 32.25 | 54.80 |
| 全程 | 1,025 | 64.05 | 63.86 | 33.71 | 55.98 |

- **现场实时**。帧号缺 1 对。1,025 对两眼均有手，1,022 对至少一只手有 ≥8/21 点通过几何检查。PC 从识别进程收到帧对到输出坐标的耗时中位数 36.93 ms，P95 为 60.06 ms，含流水线排队。未测曝光到显示或发声的总延迟。帧率与延迟要分开评价。
- **现场误报**。原始报告有 543 对通过单手五指检查，15 对误报第二只手，其中 2 对误报十指齐全。14.67–15.11 s 的关节坐标显示一组小手形状出现在主手的指尖附近。只保留了本次计时的坐标，无法复查该段原始像素。
- **事后用同一段坐标复核**。加入相近深度、手掌相对尺寸、掌心到指尖距离三项检查，剔除了上述 15 对中的额外手。单手五指直接齐全剩 540 对，平均 4.37 个可信指尖。允许 ≤50 ms 的深度估计后为 896 对。后两列沿用原始计时，未重新测量新增逻辑的现场耗时。去重规则可能抑制真正靠得很近或投影缩短的第二只手，需独立双手样本验证。
- **结论**。单手配对超过 60 Hz。单手五指持续有效、双手十指、实际触键准确度均未达成或尚未验证。几何通过率不等于位置准确率。
- **性能参考**。直接传 640×480 RGB565 双目约 34.5 对/秒。板上 ARM 对每眼隔行隔列取样，长测发出 61,177 对、帧号缺 9 对，64.14 对/秒。另一次手部严重出画的 1,027 对录像，三组并行不限速回放 88.10 对/秒。最终代码按源时钟回放 64.26 对/秒，只有 740 对通过配对，源时钟有效率 46.27 帧/秒。该段用于压测和检查出画情况，与上表是不同数据。

## 计算分工

1. **板卡 PL** 沿用 J6 的 OV5640 双路采集、合帧和 DDR 写入。保持 profile 5 和自动曝光。裸手通路不依赖原来的色标识别。
2. **板卡 ARM** 通过原驱动持有同一帧的 R/L 缓冲区，`sample.c` 用 NEON 读取偶数行列。释放后将 RGB565 通过直连千兆以太网发送。无新位流、无网络模型上板。
3. **PC** 用 MediaPipe Hand Landmarker 的 VIDEO 模式和 XNNPACK CPU。各组检测器各自保持时间顺序，两眼使用同一采集时间戳。每组独立跟踪，按原帧序收集结果。队列最多留 3 对，超载会掉帧，按帧号计数。没有用 GPU。
4. **PC 双目** 预览和模型输入上下翻转，恢复全幅坐标时 y = 480 − step − 480 × y_norm。按 R|L 的 K、D、R、P 去畸变和校正。视差为校正后 L 的 x 减 R 的 x 再扣主点差。通过 P2 的平移项计算深度，再转回 R 相机坐标系，单位 mm。深度要求 140–850 mm，视差为正，两眼在画内，校正后纵向残差 ≤2.5 个全幅像素。相同手指索引配对，以有效点数和残差解一对一分配。可选 LK 由另一眼检测结果初始化，检查双向误差、光度误差、位移和视差。没有使用模型预测的单目 z。
5. **显示估计** 仅当该手仍已配对、手别唯一且指尖在 R 图内时，用当前 R 视线与最近的实测深度加整手深度变化估算。限深度变化 <40 mm、像素移动 <36、间隔 ≤50 ms。估计值写入 `preview_tips`，不会回写 `xyz`，也不会驱动触键。网页绿点仅代表直接匹配。模型左右手标签受镜像影响，未做物理左右手标定。

## 复现

### PC 环境

Windows 实测 CPython 3.13.18。以下命令在本仓库根目录执行。把模型与录制数据放在仓库之外，使用新建的空输出目录。

```powershell
$lab = Join-Path (Split-Path -Parent (Get-Location).Path) 'BareHandLab'
$src = Join-Path (Get-Location).Path 'modules/barehand'
$run = Join-Path $lab 'env/Scripts/python.exe'
$model = Join-Path $lab 'hand_landmarker.task'
if (!(Test-Path $run)) { py -3.13 -m venv "$lab/env" }
& $run -m pip install -r "$src/requirements.txt"
if (!(Test-Path $model)) {
  Invoke-WebRequest 'https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task' -OutFile $model
}
if ((Get-FileHash $model).Hash -ne 'FBC2A30080C3C557093B5DDFC334698132EB341044CCEE322CCF8BCF3607CDE1') { throw 'model checksum mismatch' }
& $run "$src/test_bare.py" -v
```

本机已有 uv 管理的实验环境，可直接使用该解释器。若该环境未安装 pip，依赖安装命令可替换为 `uv pip install --python $run -r "$src/requirements.txt"`。几何与输入测试无需下载模型或连接板卡。

### 板卡和预览

使用已按 J6 交接流程部署的板端目录，其中包含 `modules/vision/vivado/vga60/runtime` 和 `handoff/calibration`。冷启动时按原流程执行暂存目录的 `boot.py`，确认 READY 5 和 VDMA halted。已加载且空闲时跳过加载。不要在其他采集程序运行时热切换。另将本目录的 sender.py、sample.c 复制到独立的同级目录 bare_bh01。板端在可使用 PYNQ 和硬件驱动的环境下，从部署根目录执行下列命令。

```sh
gcc -Wall -O3 -fPIC -shared -mcpu=cortex-a9 -mfpu=neon ../bare_bh01/sample.c -o ../bare_bh01/sample.so
OPENBLAS_NUM_THREADS=1 python3 -Bu ../bare_bh01/sender.py --step 2 --seconds 600
```

仅在受信任的直连网段使用。默认板卡 192.168.137.99，PC 192.168.137.100，可配置 --bind、--peer 和 --host。明文 TCP 单客户端，等待连接 40 s。PC 先启动接收，再用另一个终端运行推理（两者均先设置上文变量）。

```powershell
& $run "$src/capture.py" --out "$lab/run01"
# 另一终端
& $run "$src/bare.py" --model $model --lanes 3 --threads 2 --refine --seconds 300 --view 18767 --out "$lab/trial01"
```

- 打开 [实时骨架](http://127.0.0.1:18767/)。黄框是约 60–75 cm 工作距离的保守构图提示，两个画面各自要看到同样的完整手。点「开始测量」后先倒数 3 秒，再依提示完成 16 秒试验。每次运行只测一轮，完成后骨架页停止。原始预览另在 [采集页](http://127.0.0.1:18766/)，仅在该页点「开始采集」才录制原始图像，约 315 MB/轮。
- 推理结束后在 PC 执行 `New-Item -ItemType File -Path "$lab/run01/stop"`，确认板端输出 CLOSED。下一轮用新目录。实时推理端读取 127.0.0.1 的 47129 端口，板端端口为 47128。
- 每帧头部为小端 `<4sIQI`，依次是 BH01、32 位帧号、64 位微秒时间、降采样步长 1 或 2。随后是 1280 × 480 × 2 / step² 字节交错行内 R|L 图。保持原有硬件接口不变。

### 离线复核

```powershell
$take = Get-ChildItem "$lab/run01/*.raw" | Sort-Object LastWriteTime | Select-Object -Last 1
& $run "$src/bare.py" --input $take.FullName --model $model --out "$lab/replay01" --lanes 3 --threads 2 --refine --pace
& $run "$src/rescore.py" "$lab/trial01"
```

去掉 --pace 可测不限速吞吐。--save 64 每 64 帧保存一张骨架图，可能影响计时。rescore.py 读取已完成的计时试验，使用原有坐标复核去重和补点，无需重跑神经网络。不得据此推断新版实时延迟。

- report.json 中 trial 对应实际测量窗口，all 还包含等待时间。hz 取完成帧数减一除以首末完成时间差，有效率同样排除第一个样本。source_ 前缀使用板端时间戳。input_gaps 是从采集到当前处理进程的帧号缺口。
- track.npz 中 uv 为原始 R/L 模型像素，xyz 为每帧按 R 检测顺序排列的两组 21×3 坐标，缺测为 NaN。left_index 是对应 L 索引，-1 表示无匹配。labels 为模型标签。检测顺序可能跨帧变化。preview_tips 为每手五指显示坐标。rows 依次记录帧号、板端微秒、完成时钟、处理毫秒、R 手数、L 手数、最小手数、配对手数、三维点数、指尖数、双手标签一致标志、至少一手五指齐全、估计后至少一手五指齐全、估计后十指齐全。
- 下一轮优先验证两手同框，记录平移、交叉与快速落指。使用独立按键事件或平面标定核验触键误差，保留单手、空场作误报对照。
