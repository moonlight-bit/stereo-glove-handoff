"""Build HandInput fields for offline replay. See modules/fusion/hls/hand_core.hpp.
All sources must already share a clock and calibrated coordinate frames.
"""
import math


def vector(values, n):
    if len(values)!=n or not all(math.isfinite(x) for x in values):
        raise ValueError('Invalid sensor vector')
    return list(values)


def hand_fields(timestamp_us, wrist_mm, imu, flex_raw):
    if not isinstance(timestamp_us,int) or timestamp_us<0:
        raise ValueError('Expected nonnegative integer microseconds')
    # HandInput has no flex validity flag. Never silently substitute an open hand.
    if len(flex_raw)!=5 or any(type(x) is not int or not 0<=x<=65535 for x in flex_raw):
        raise ValueError('Expected five uint16 flex values, thumb first')
    pos = vector(wrist_mm,3) if wrist_mm is not None else [0.]*3
    q,a,w = [1.,0.,0.,0.],[0.]*3,[0.]*3
    if imu is not None:
        q = vector(imu['wxyz'],4)
        length = math.sqrt(sum(x*x for x in q))
        if not .8<=length<=1.2:
            raise ValueError('Invalid quaternion magnitude')
        q = [x/length for x in q]
        a = vector(imu['linear_acceleration_m_s2'],3)
        w = vector(imu['gyro_rad_s'],3)
    return dict(timestamp_us=timestamp_us & 0xffffffff, camera_valid=int(wrist_mm is not None),
                imu_valid=int(imu is not None), reserved0=0,
                camera_position=[x*.001 for x in pos], imu_quaternion=q,
                linear_acceleration=a, angular_velocity=w, flex_raw=list(flex_raw),reserved1=0)
