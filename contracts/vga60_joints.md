# VGA 关节流 v1

[发送端](../integration/software/ps/vga_joints.py) · [电脑验证和统计](../integration/software/pc/vga_monitor.py) · [实测与启动](../integration/VGA60_PCLK.md)

## 选用数据源

| 用途 | 入口 | 说明 |
| --- | --- | --- |
| 新接显示、仿真或录制 | UDP 47001 | 每个数据报一份 UTF-8 JSON，包含缺测状态、原始值与滤波值。网页接收器也占用此口。 |
| 同一板上的应变融合 | `/dev/shm/joints.json` | 原子替换的同一份最新 JSON。既有 `merge_angles` 使用板端单调时钟检查 50 ms 时效。 |
| 兼容既有显示程序 | UDP 47000 | 仅在指定 `--preview-hand-port 47000` 时发送[84 字节 HAND v2](hand_sensor_frame.md)。若由 `board_stream.py` 负责融合和发送，关闭视觉预览发送端。 |
| 无板回放 | [计时 CSV](../integration/vga60_pclk_windows.csv) | 选 `trial=b`，按 `pc_s` 还原接收时序，或按 `pl_us` 的相对差值还原采集时序。空角度字段表示缺测。 |

## 47001 字段

下表适用于 `--pclk --mode dual`。每帧至多两个手指键名，`index` 为食指，`middle` 为中指。两指均从近端到远端排列三个点，颜色分别为红绿蓝、蓝红绿。

| 字段 | 解释 |
| --- | --- |
| `kind`、`mode`、`detector` | 分别为 `vga60.joints.v1`、`dual`、`pl_rl` |
| `seq` | 本次程序的发送序号，从 0 开始。重启时新建接收会话。 |
| `source_frame_id` | 32 位源帧号，用于排查采集跳号和去重。仅用 UDP 序号无法判断源跳号。 |
| `capture_boundary_timestamp_us` | PL 的 64 位帧边界时间，单位微秒。与 PC 时钟无公共零点。 |
| `monotonic` | 板端取到一对图的单调秒，仅在同一板上比较。 |
| `status` | `both` 为双指完整，`partial` 为仅一指有效。其余如 `waiting`、`ambiguous`、`missing_0_red`、`hardware`、`expired` 都不能算作完整观测。 |
| `degrees`、`filtered_degrees` | 手指名到角度的映射。相邻两段的无符号夹角，单位度，共线伸直为 0°。每根手指只有一个测量角。 |
| `xyz_mm` | 每指三个三维点，位于第一眼 R 的光学坐标系，单位毫米。 |
| `uv` | 每指两组原图像素点，顺序为 R、L。每组包含三个 `[u,v]`，坐标原点均为各自 640×480 图像左上角。 |

仅消费当前 `degrees` 中存在的手指，对该指优先取 `filtered_degrees`。上层可以短时保持姿态，但必须明确标记缺测，禁止将保持值计入有效帧率。时间戳差用于驱动回放或滤波，不能直接用于估算 PC 延迟。

HAND 预览使用五通道顺序中的第 2、3 通道传食指、中指，取整规则为 `round(4095 * min(1, angle_deg/110))`。缺测指和未观测指填 0，腕部位置与 IMU 姿态有效标志均为 0。此格式无法区分伸直和缺测。一次只启动一个 47000 发送端。
