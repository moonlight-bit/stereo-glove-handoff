"""On-board load comparison. Artificial stereo dots at observed VGA scale only."""
import time
from vga_pixel_probe import (Path, ROOT, tempfile, cv2, np, Matcher, Output, config,
                             run, open_hardware, TestFrame, STRIDE, argparse, json, ipaddress)
from sparse_l import SparseL


def pattern(dx):
    # Coordinates rounded from one valid observation. No live hand or
    # physical ground truth. Force roughly 30px diameter for both eyes.
    right = [(300,201),(238,170),(185,149),(257,286),(200,269),(139,260)]
    left = [(435,209),(371,176),(317,155),(393,293),(335,274),(273,265)]
    colors = (0xf800,0x07e0,0x001f,0x001f,0xf800,0x07e0)
    pixels = []
    for side,centers in enumerate((right,left)):
        x0 = min(x for x,y in centers)-26
        target = np.zeros((200,226),dtype='<u2')
        for (x,y),color in zip(centers,colors):
            cv2.circle(target,(x-x0+dx,y-123),15,color,-1)
        pixels.extend((y*STRIDE + 2*(x0+side*640),row.tobytes())
                      for y,row in enumerate(target,123))
    return pixels, None


class Probe(TestFrame):
    def __init__(self, hw):
        super().__init__(hw)
        self.targets = [pattern(i%11-5) for i in range(64)]
        self.detector = SparseL()
        self.compute_ms = []
        self.inject_ms = []

    def eyes(self, token):
        # Reuse the normal test lease and injection checks, but run the
        # sparse detector, never modifying the installed camera driver.
        self.start = time.monotonic()
        return self.inject(token, self.read_target)

    def read_target(self, hw, token):
        self.ready = time.monotonic()
        self.inject_ms.append(1000*(self.ready-self.start))
        return self.detector.eyes(hw,token)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--frames',type=int,default=600)
    p.add_argument('--test-host',type=ipaddress.IPv4Address)
    args=p.parse_args()
    if not 2 <= args.frames <= 6000:
        p.error('use 2 to 6000 frames')
    cv2.setNumThreads(1)
    cal = ROOT/'handoff/calibration'
    detector = Matcher(cal/'stereo_vga5.npz','dual',True)
    host = str(args.test_host) if args.test_host else None
    with tempfile.TemporaryDirectory(dir='/dev/shm') as tmp:
        out = Output(Path(tmp)/'dry.json',host,47910,47911 if host else None)
        def publish(doc):
            doc['synthetic_rgb565'] = True
            doc['detector'] = 'pl_r_sparse_l'
            out(doc)
            probe.compute_ms.append(1000*(time.monotonic()-probe.ready))
        hw = open_hardware(config(cal/'glove_vga5.json'))
        try:
            probe=Probe(hw)
            report=run(probe,'dual',detector,publish,args.frames,lambda:False)
            report['inject_ms']=np.percentile(probe.inject_ms,[50,95,99]).round(3).tolist()
            report['target_to_output_ms']=np.percentile(probe.compute_ms,[50,95,99]).round(3).tolist()
        finally:
            hw.close()
            out.close()
    print(json.dumps(dict(synthetic_before_pl=True,load_probe=report)))


if __name__=='__main__':
    main()
