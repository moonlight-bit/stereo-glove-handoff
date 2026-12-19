"""Synthetic 64 Hz observations for a scripted teaching exercise. No hardware access."""
import json
from pathlib import Path
from piano import BASE, NAMES

def xyz(x,height,pad=9,y=50):
    return [[x,160-y+t,700-height-pad] for t in (52,28,8)]


def samples():
    return dict(source='synthetic', key_mm=24,depth_mm=120,margin_mm=2,timeout_ms=80,
                min_gap_mm=3,max_fit_error_mm=3,
                corners_camera_mm=[[0,160,700],[168,160,700],[168,40,700],[0,40,700]],
                check_camera_mm=[[24,90,700],[144,100,700]],check_keyboard_mm=[[24,70,0],[144,60,0]],
                fingers={k:dict(forward_mm=8,
                     touch=[xyz(12+24*j,(i%3)-1,9+j) for i in range(30)],
                     hover=[xyz(12+24*j,12+(i%3),9+j) for i in range(30)])
                     for j,k in enumerate(NAMES)})


def row(i,index=(12,16),middle=(36,16)):
    coords={k:xyz(*v,pad=9+j) for j,(k,v) in enumerate(zip(NAMES,(index,middle))) if v is not None}
    angles={k:0 if coords[k][-1][2]<680 else 26 for k in coords}
    return dict(kind='vga60.joints.v1',mode='dual',detector='pl_rl',seq=i,source_frame_id=i,
                capture_boundary_timestamp_us=i*15625,status=['waiting','partial','both'][len(coords)],
                degrees=angles,filtered_degrees=angles,xyz_mm=coords)


def demo():
    for i in range(240):
        # C4 with index, D4 with index (wrong), tracking loss, E4 (wrong key),
        # D4 with middle, then C4 with index.
        a,b=(12,16),(36,16)
        if 18<=i<39 or 196<=i<216:a=(12,0)
        if 60<=i<89:a,b=(36,0),(60,16)
        if 93<=i<108:b=None
        if 120<=i<137:b=(60,0)
        if 153<=i<177:b=(36,0)
        yield row(i,a,b)


if __name__=='__main__':
    from calibrate import fit
    out=BASE/'build'
    out.mkdir(exist_ok=True)
    data=samples()
    (out/'samples.demo.json').write_text(json.dumps(data,indent=2),encoding='utf8')
    (out/'keys.demo.json').write_text(json.dumps(fit(data),indent=2),encoding='utf8')
    (out/'demo.jsonl').write_text(''.join(json.dumps(v)+'\n' for v in demo()),encoding='utf8')
    # Independent of the detector. These are the synthetic physical strikes, including mistakes.
    (out/'truth.demo.csv').write_text(
        'time_ms,note,finger\n281.25,C4,2\n937.5,D4,2\n1875,E4,3\n2390.625,D4,3\n3062.5,C4,2\n',
        encoding='ascii')
