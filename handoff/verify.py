from pathlib import Path
import sys, subprocess
base=Path(__file__).resolve().parents[1]
sw=base/'modules/vision/vivado/optimized_xyz/software/marker_ingress_v2'
data=base/'glove_analysis'
runs=[(sw,[sys.executable,'test_marker_tracks.py']),(sw,[sys.executable,'test_dual.py',data/'stereo_38pairs_25mm.npz',*sorted(data.glob('glove_*'))]),(sw,['node','test_hand.cjs']),(sw,['node','test_joint.cjs']),(data,[sys.executable,'replay.py'])]
for cwd,args in runs:
 print('>>>', args[1],flush=True)
 subprocess.run(args,cwd=cwd,check=True)
