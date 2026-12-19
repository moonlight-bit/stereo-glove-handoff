# 三色刚性腕标接入（待上板）

以 efe7727 为底，复用 handoff/overlay 像素配对版。PL 负责采集、DDR 读取、颜色分割、游程连通域和一阶矩。PS 只读区域记录，选择每色一个点，按 R、L 顺序校正并三角化，原子写入共享内存。board_stream 用 IMU 姿态和腕标偏移恢复腕心，随应变值发送 HAND v2。只在新视觉帧置 camera_valid。使用发送时最新 IMU，未做曝光时刻插值。

仅适用固定红绿蓝三点。手指贴纸、重复同色多指不能作为腕标。需实测 wrist-ring-calibration.v1 的 camera_from_imu_world 旋转矩阵、每个 markers 项的 id、color、offset_sensor_m（腕心到贴纸、IMU 局部轴、米）。勿使用纸板或单指示例尺寸。

按 handoff/START.md 核对相机、DDR 保留、时钟和 overlay，确认无其他读者。保留仓库相对路径，在板端根目录执行。先测试 600 帧，正常退出后再启动连续模式。硬件异常先检查 DMA 和租约。

~~~sh
sudo python3 integration/software/ps/pl_wrist.py --frames 600
sudo python3 integration/software/ps/pl_wrist.py --frames 0
# 另一终端，将变量设为实际地址和标定路径
python3 integration/software/ps/board_stream.py --host "$PC_IP" --vision-json /dev/shm/wrist.json --wrist-calibration "$RING_JSON" --vision-max-age 0.05 --rate 100
~~~

连续可见时记录 unique_hz（去重帧）、valid_hz（三色有效三角化）、gaps 和 duplicates。另在 PC 统计每秒 camera_valid 包和丢包，三项频率均须接近 60 才算达标。UDP 总频率不代表视觉频率。640×720 每眼在 60 Hz 下要求双眼合计 55.296 Mpixel/s，尚未测量。切换本地 VGA60 native 需适配帧租约、行宽高和边界判定并重新双目标定。

PC 回归使用 python -m unittest discover -s integration/tests。合成测试用实测内外参投影已知三点，覆盖眼序、单位、腕心和缺色拒绝。测试耗时不能代表板卡帧率。
