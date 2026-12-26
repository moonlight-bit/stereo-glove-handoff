# 猜拳对战服务 · rps.live.v1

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

- `phase` 按 idle → count → throw → reveal → result 变化，未锁定时略过 reveal。result 保持到下一局。round 从 1 开始，尚未开始时为 0。source 标识 J6 或 replay。BHN1 是保留的实验路径，本版实测只用 J6。
- `seq` 为相机帧号，按 32 位无符号数处理回绕。stamp 为相机微秒时间。t 是相对板端口令的毫秒数，负值表示倒计时。游戏计时不依赖浏览器渲染。hz 为最近至多 120 对的处理频率。ms 是同一窗口下每对从视觉处理到判局的平均计算时间，不含等待采集、JPEG、传输与显示。gaps 是源序号的累计缺口。
- `player` 为当前识别，0 石头、1 剪刀、2 布，−1 未识别。score 为模板区分度，并非概率。box 是右眼 160×120 坐标的 [x,y,w,h] 或 null。ready 表示握拳准备通过。jpeg 为右眼 JPEG 的 Base64 或 null，不要把预览帧率当作识别帧率。
- `choice` 是机器已锁定的手势，锁定前为 null。lock 是锁定帧序号。scores 按 human、machine、draw、void 分开累计。
- `result` 含本局 round、winner、human、machine、predicted、reason、lock_seq、lock_ms、gaps、votes、recognized、score、hz 和 max_ms。predicted 是锁定时看到的玩家手势。human 是判分时段单独读到的玩家手势。无效原因 ready、late、unclear 分别对应准备未通过、锁定超时和判分样本不足或分歧。max_ms 只统计本局视觉与判局的单帧最长耗时。hz 仅覆盖本局。

## 复盘

复盘记录使用 ms、seq、label、locked 和 jpeg。ms 相对出拳口令，locked 仅标记实际锁定的那帧。有锁定时强制保存该帧。慢放采用实际时间间隔的四倍。预览采用间隔采样，缺少的中间帧不会插值。

可选的板端 JSONL 记录用 result 和 trace 复核，trace 每项为相对口令的微秒、帧号、手势、区分度，约从口令前 600 ms 开始，没有图像。所有时长均按源时钟统计。电脑离线模式使用合成的 64 Hz 时基，不能作为板端性能证据。
