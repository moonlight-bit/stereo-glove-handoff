"""Recover a recent marker triplet from native-resolution windows, never old positions."""
import cv2
import numpy as np


def regions_near(pixels, side, previous):
    regions = []
    for idx,(color,lo,hi,s,v) in enumerate((
            ('red',0,12,112,32),('green',32,84,60,28),('blue',96,137,75,24))):
        u,w = previous[idx]
        x0,y0=max(0,int(u)-62),max(0,int(w)-62)
        offset = 640*side
        raw = pixels[y0:min(720,int(w)+63),offset+x0:offset+min(640,int(u)+63)]
        rgb = cv2.cvtColor(np.ascontiguousarray(raw).view(np.uint8).reshape(*raw.shape,2),cv2.COLOR_BGR5652RGB)
        hsv = cv2.cvtColor(rgb,cv2.COLOR_RGB2HSV)
        mask = cv2.inRange(hsv,(lo,s,v),(hi,255,255))
        if idx==0:
            mask |= cv2.inRange(hsv,(165,s,v),(179,255,255))
        mask = cv2.medianBlur(mask,3)
        mask = cv2.morphologyEx(mask,cv2.MORPH_CLOSE,np.ones((5,5),np.uint8))
        for c in cv2.findContours(mask,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)[-2]:
            a=cv2.contourArea(c)
            if not 28<=a<=2000:
                continue
            x,y,b,h=cv2.boundingRect(c)
            if min(x,y)==0 or x+b>=mask.shape[1] or y+h>=mask.shape[0]:
                continue
            m=cv2.moments(c)
            regions.append(dict(color=color,bbox=(x+x0,y+y0,b,h),area_px=a,
                                u=x0+m['m10']/a,v=y0+m['m01']/a))
    return regions

