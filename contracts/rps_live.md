# 猜拳对战服务 · rps.live.v2

服务默认在 18769 端口运行。只允许配置的单台演示电脑通过直连网段访问。界面与接口同源，Host 必须匹配绑定的地址及端口，POST 要求匹配的 Origin。没有口令、TLS 和公网访问支持。禁止对外转发。采集驱动由服务单独占用。

| 方法 | 路径 | 行为 |
| --- | --- | --- |
| GET | `/` | 内嵌中文页面、SVG 机械手和浏览器逻辑 |
| GET | `/state` | 最新 JSON 状态，不含 JPEG，尚未有帧时为空对象 |
| GET | `/live` | EventSource，每条 data 为 JSON 状态，部分带 jpeg 字段的非空值 |
| POST | `/go` | 只在 idle 或 result 接受下一局，冲突返回 409。按下一对相机帧开始处理 |
| GET | `/replay` | 最近一局的内存预览帧数组。开始下一局时清空 |
| POST | `/stop` | 令主循环停止，驱动回收最后的写入和占用。等待 STOPPED 和进程正常退出 |

## 状态

- `phase` 按 idle → count → throw → reveal → result 变化，未锁定时略过 reveal。result 保持到下一局。round 从 1 开始，尚未开始时为 0。`mode` 为 `entry-v2-span`。source 标识 J6 或 replay，另有 RPS1 和 BHN1 实验路径。正式实测只用 J6。
- `seq` 为相机帧号，按 32 位无符号数处理回绕。stamp 为相机微秒时间。t 是相对板端口令的毫秒数，负值表示倒计时。游戏计时不依赖浏览器渲染。hz 为最近至多 120 对的处理频率。ms 是同一窗口下每对从视觉处理到判局的平均计算时间，不含等待采集、JPEG、传输与显示。gaps 是源序号的累计缺口。
- `player` 为当前识别，0 石头、1 剪刀、2 布，−1 未识别。score 为模板区分度，并非概率。box 是右眼 160×120 坐标的 [x,y,w,h] 或 null。`ready` 表示倒计时末尾连续空场检查通过。`present` 代表检测到前景，即使未知手势也可能为真。`eligible` 代表本帧满足参与锁定的位置、双眼和面积要求。`entered` 表示本局已确认入镜。jpeg 为右眼 JPEG 的 Base64 或 null，不要把预览帧率当作识别帧率。
- `choice` 是机器已锁定的手势，锁定前为 null。lock 是锁定帧序号。scores 按 human、machine、draw、void 分开累计。
- `result` 含本局 round、winner、human、machine、predicted、reason、lock_seq、entry_ms、lock_ms、reaction_ms、final_ms、gaps、votes、recognized、score、hz 和 max_ms。predicted 是锁定时看到的玩家手势。human 是判分时段单独读到的玩家手势。`entry_ms`、`lock_ms`、`final_ms` 分别是相对口令的入镜、锁定、判分开始时间，`reaction_ms` 是入镜到锁定的时间，没有对应事件时为 null。无效原因 ready、empty、late、unclear 分别对应末段未空场、未确认入镜、锁定超时和判分样本不足或分歧。max_ms 只统计本局视觉与判局的单帧最长耗时。hz 仅覆盖本局。

## 复盘

复盘记录使用 ms、seq、label、locked 和 jpeg。ms 相对出拳口令，locked 仅标记实际锁定的那帧。有锁定时强制保存该帧。慢放采用实际时间间隔的四倍。预览采用间隔采样，缺少的中间帧不会插值。

可选的板端 JSONL 记录用 result 和 trace 复核，trace 约从口令前 600 ms 开始。每项按顺序为相对口令的微秒、帧号、手势、区分度、前景标志、可参与锁定标志、两眼前景总面积、距离诊断和两眼框。距离诊断为空数组或 [是否应用展开辅助, 石头距离, 剪刀距离, 布距离]，记录辅助处理后的距离。每个框为 [x,y,w,h] 或 null。日志不含图像。游戏时长用源时钟，计算耗时用板端单调时钟。电脑离线模式使用合成的 64 Hz 时基，不能作为板端性能证据。
