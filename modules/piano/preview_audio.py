"""PC preview only. The optional encoder is never imported by the J6 player."""
from contextlib import contextmanager
import math
import subprocess
import tempfile
from pathlib import Path
import wave

import numpy as np


def soundtrack(score,speed,path):
    rate=44100
    duration=max(n['time_ms']+n['duration_ms'] for n in score['notes'])
    mix=np.zeros(int((duration+900)*rate/(1000*speed)))
    for n in score['notes']:
        start=round((650+n['time_ms'])*rate/(1000*speed))
        hold=n['duration_ms']*.001/speed
        end=min(len(mix),start+int(rate*(hold+.42)))
        t=np.arange(end-start)/rate
        semitone='C D EF G A B'.index(n['note'][0])+('#' in n['note'])
        phase=2*math.pi*440*2**((semitone-9)/12)*t
        signal=np.zeros_like(t)
        for h,amp in enumerate((1.,.53,.19,.14,.07,.055,.02,.016),1):
            p=phase*h*(1+.00008*h*h)
            signal+=amp*(np.sin(p)+.34*np.sin(p*1.002))*np.exp(-t*(1.35+.46*h))
        mix[start:end]+=signal*(1-np.exp(-450*t))*np.exp(-16*np.maximum(0,t-hold))
    mix[-600:]*=np.linspace(1,0,min(600,len(mix)))
    with wave.open(str(path),'wb') as stream:
        stream.setparams((1,2,rate,0,'NONE','NONE'))
        stream.writeframes((mix*28000/max(.1,np.max(np.abs(mix)))).astype('<i2').tobytes())


@contextmanager
def encoder(dest,score,speed):
    import imageio_ffmpeg
    with tempfile.TemporaryDirectory() as folder:
        audio=Path(folder)/'preview.wav'
        soundtrack(score,speed,audio)
        cmd=[imageio_ffmpeg.get_ffmpeg_exe(),'-v','error','-n','-f','rawvideo',
             '-s','1280x720','-pix_fmt','bgr24','-r','30','-i','-','-i',str(audio),
             '-c:v','libx264','-crf','17','-pix_fmt','yuv420p','-c:a','aac','-b:a','128k',
             '-movflags','+faststart',str(dest)]
        with subprocess.Popen(cmd,stdin=subprocess.PIPE) as proc:
            try:
                yield proc.stdin
            finally:
                proc.stdin.close()
        if proc.returncode:raise RuntimeError('Video encoding failed')
