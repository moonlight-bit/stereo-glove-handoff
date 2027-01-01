"""Run VGA recognition and HDMI on the already-loaded AB30 diagnostic overlay. XYZ disabled."""
from pathlib import Path
import sys,json,time,argparse
HERE=Path(__file__).resolve().parent
SHARED=HERE.parents[1]/'optimized_xyz/software'
sys.path[:0]=[str(HERE.parent/'display_lite'),str(SHARED/'hls_markers'),str(SHARED)]
from run_direct_board import DirectMarkerHardware,SLOTS
from marker_display_control import SparseMatcher
class VgaMatcher(SparseMatcher):
 def __init__(self):
  super().__init__(HERE/'build/libmarker_match.so')
  self.config.right_y_shift_px=0.0
from doublebuffer_display import CoherentDisplay

def process_candidates(candidates,timings,matcher):
 errors=timings['L']['errors']|timings['R']['errors']
 if errors:return {'L':[],'R':[]},[],errors
 selected,matches=matcher.process(candidates)
 return selected,matches,0

def main():
 p=argparse.ArgumentParser();p.add_argument('--frames',type=int,default=120)
 p.add_argument('--display-hz',type=float,default=60)
 p.add_argument('--mode',choices=('capture','recognition','hdmi','full'),default='full')
 p.add_argument('--output',default=str(HERE/'build/results'))
 a=p.parse_args()
 if a.frames<=0 or not 0<a.display_hz<=60:p.error('use a finite frame count and valid display rate')
 out=Path(a.output);out.mkdir(parents=True,exist_ok=True)
 from guard import check_board
 from pynq import PL
 check_board(PL,cold=False)
 matcher=VgaMatcher()
 hw=DirectMarkerHardware(json.loads((SHARED/'glove_color_thresholds.json').read_text()))
 display=CoherentDisplay(hw) if a.mode in ('hdmi','full') else None
 if display is not None:
  original_wait=hw.wait
  def service_wait(condition,name,timeout=3):
   def serviced_condition():
    display.poll_render();display.poll_scanout()
    return condition()
   return original_wait(serviced_condition,name,timeout)
  hw.wait=service_wait
 rows=[];index=0;last_display=None;previous=None;epoch=time.monotonic();error_frames=0;display_updates=0
 source_sample=(epoch,hw.camera.read(8));source_hz=0.0;source_gaps=0

 try:
  hw.start_capture(SLOTS[0])
  while index<a.frames:
   started=time.monotonic()
   if display is not None:display.poll_render();display.poll_scanout()
   token=hw.acquire_pair();acquired=time.monotonic()
   if previous is not None:assert 0<(token['frame_id']-previous)&0xffffffff<0x80000000
   if previous is not None:source_gaps+=max(0,((token['frame_id']-previous)&0xffffffff)-1)
   previous=token['frame_id']
   if index+1<a.frames:hw.start_capture(SLOTS[1] if token['base']==SLOTS[0] else SLOTS[0])
   armed=time.monotonic();candidates={};timings={}
   for eye in ('L','R'):
    candidates[eye],timings[eye]=hw.eye(token,eye) if a.mode in ('recognition','full') else ([],{'errors':0})
   scanned=time.monotonic();selected,matches,errors=process_candidates(candidates,timings,matcher);matched=time.monotonic()
   if index%60==0 and index:
    count=hw.camera.read(8);source_hz=((count-source_sample[1])&0xffffffff)/(matched-source_sample[0]);source_sample=(matched,count)
   error_frames+=int(bool(errors))
   result=dict(snapshot_sequence=index,source_frame_id=token['frame_id'],selected=selected,matches=matches,
    candidates=candidates,timings=timings,metric_coordinates_available=False,metric_valid=False,
    recognition_fps=index/max(.001,time.monotonic()-epoch) if a.mode in ('recognition','full') else 0,capture_fps=source_hz,
    frame_errors=errors,error_frames=error_frames,xyz_status='frame_capacity_overflow' if errors else 'vga_uncalibrated')
   if display is not None and (last_display is None or time.monotonic()-last_display>=1/a.display_hz):
    result['display']=display.update(token,result);last_display=started;display_updates+=int(not result['display'].get('skipped',False))
   rendered=time.monotonic();hw.release_pair();released=time.monotonic()
   result['cycle_ms']=(time.monotonic()-started)*1000
   rows.append(dict(completed_monotonic_ns=int(time.monotonic()*1000000000),source=token['frame_id'],pairs=len(matches),frame_errors=errors,cycle_ms=result['cycle_ms'],display=result.get('display'),
    capture_wait_ms=(acquired-started)*1000,rearm_ms=(armed-acquired)*1000,scan_ms=(scanned-armed)*1000,match_ms=(matched-scanned)*1000,
    render_ms=(rendered-matched)*1000,release_ms=(released-rendered)*1000,eyes=timings,source_hz=source_hz,source_gaps=source_gaps))
   # Keep the timed loop free of per-frame filesystem writes.
   index+=1
  if display is not None:hw.wait(display.poll_render,'final render drained')
  elapsed=time.monotonic()-epoch
  summary=dict(status='CAPACITY_ERRORS' if error_frames else 'COMPLETED_NOT_FPS_ACCEPTED',frames=index,completed_hz=index/elapsed,display_updates=display_updates,
   mode=a.mode,frame_errors=error_frames,source_gaps=source_gaps,source_hz=source_hz,render_submitted_hz=display_updates/elapsed,display_vdma_status=hex(display.vdma.read(4)) if display else None,
   note='VGA60 experimental; completion rate and HDMI new-image rate require board measurement. XYZ disabled until VGA calibration.')
  if display is not None:
   summary['scanout_ack_count']=display.presented_count
   summary['scanout_ack_hz']=(display.presented_count-1)/(display.last_presented-display.first_presented) if display.presented_count>1 else None
   summary['display_diagnostics']=display.statistics()
   (out/'presentation_events.json').write_text(json.dumps(list(display.presentation_events)))
  # AB30 camera GPIO carries VSYNC counters, not the original overflow counter.
  summary['camera_overflows']=None
  summary['camera_overflow_observable']=False

  (out/'rows.json').write_text(json.dumps(rows));(out/'summary.json').write_text(json.dumps(summary,indent=2))
  print(json.dumps(summary),flush=True)
 finally:hw.close()

if __name__=='__main__':main()
