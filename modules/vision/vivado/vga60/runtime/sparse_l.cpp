// Profile 5: a PL detection in R seeds an independent search in L.
// No full frame copy, no temporal extrapolation. The search envelope assumes
// the current rig orientation, 35 mm baseline and approximately 8 mm dots.
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#if defined(__ARM_NEON) && !defined(SCALAR_SCAN)
#include <arm_neon.h>
#endif
using std::min;
using std::max;

namespace {
inline int colour(uint16_t pix, int channel) {
    const int r = (pix >> 8) & 248, g = (pix >> 3) & 252, b = (pix & 31) << 3;
    // Count votes, not brightness. The second sensor often reports black
    // pixels interleaved with saturated pixels on the same patch.
    if (channel == 0) return r >= 16 && r >= max(g,b)+8;
    if (channel == 1) return g >= 12 && 4*g >= 5*max(r,b) && g >= min(r,b)+8;
    return b >= 16 && b >= max(r,g)+8;
}

#if defined(__ARM_NEON) && !defined(SCALAR_SCAN)
// Read consecutive, aligned 16-byte blocks from the uncached leased slot.
// Bounds are checked by the caller. All expressions fit in unsigned 16 bits.
inline uint8x8_t votes(const uint16_t *p, int ch) {
    const uint16x8_t pix=vld1q_u16(p);
    const uint16x8_t r=vandq_u16(vshrq_n_u16(pix,8),vdupq_n_u16(248));
    const uint16x8_t g=vandq_u16(vshrq_n_u16(pix,3),vdupq_n_u16(252));
    const uint16x8_t b=vshlq_n_u16(vandq_u16(pix,vdupq_n_u16(31)),3);
    uint16x8_t yes;
    if(ch==1) {
        yes=vandq_u16(vcgeq_u16(g,vdupq_n_u16(12)),
            vandq_u16(vcgeq_u16(vshlq_n_u16(g,2),vmulq_n_u16(vmaxq_u16(r,b),5)),
                      vcgeq_u16(g,vaddq_u16(vminq_u16(r,b),vdupq_n_u16(8)))));
    } else {
        const uint16x8_t val=ch==0?r:b, other=ch==0?b:r;
        yes=vandq_u16(vcgeq_u16(val,vdupq_n_u16(16)),
                      vcgeq_u16(val,vaddq_u16(vmaxq_u16(other,g),vdupq_n_u16(8))));
    }
    return vshrn_n_u16(vshrq_n_u16(yes,7),8);
}
#endif
}

// Each int[4] is {channel, x, y, radius}. Output int[7] holds measured
// {count, sumX, sumY, xmin, ymin, xmax, ymax}; count=0 means no observation.
extern "C" int scan_l(const uint16_t *pair, const int *seed, int n, int *out) {
    if (!pair || !seed || !out || n < 0 || n > 12) return -1;
    for (int k=0;k<n;++k,seed+=4,out+=7) {
        out[0]=0;
        const int ch=seed[0], x=seed[1], y=seed[2], r=seed[3];
        if (ch<0 || ch>2 || x<0 || x>=640 || y<0 || y>=480 || r<4 || r>26) continue;
        // Raw epipolar bands are only a search prior. Final y residuals are
        // checked after undistortion against the actual calibration.
        const int yc=y+1+(x+y)/85;
        const int left=x+max(36,6*r), right=min(639-r,x+13*r+9);
        const int pad=r+max(4,r/3);
        const int x0=max(0,left-pad), x1=min(639,right+pad), w=x1-x0+1;
        const int y0=max(0,yc-pad), y1=min(479,yc+pad);
        if (left>=right || w>320 || y1-y0>=70) continue;
        unsigned char mask[70*320];
        unsigned char count[320]={};  // At most 70 rows in the search band.
        for(int j=y0;j<=y1;++j) {
            const uint16_t* row=pair+j*1280+640+x0;
            unsigned char* m=mask+(j-y0)*w;
            // Paired reads reduce uncached DDR traffic on little-endian ARM.
            int i=0;
#if defined(__ARM_NEON) && !defined(SCALAR_SCAN)
            for(; i<w && (reinterpret_cast<uintptr_t>(row+i)&15); ++i)
                count[i]+=(m[i]=colour(row[i],ch));
            for(;i+7<w;i+=8) {
                const uint8x8_t v=votes(row+i,ch);
                vst1_u8(m+i,v);
                vst1_u8(count+i,vadd_u8(vld1_u8(count+i),v));
            }
            for(;i<w;++i) count[i]+=(m[i]=colour(row[i],ch));
#else
            if(x0&1) {
                count[0]+=(m[0]=colour(row[0],ch));
                ++i;
            }
            for(;i+1<w;i+=2) {
                uint32_t word;
                std::memcpy(&word,row+i,sizeof word);
                count[i]+=(m[i]=colour(uint16_t(word),ch));
                count[i+1]+=(m[i+1]=colour(uint16_t(word>>16),ch));
            }
            if(i<w) {
                const int yes=colour(row[i],ch);
                m[i]=yes;
                count[i]+=yes;
            }
#endif
        }
        int prefix[321]={};
        for(int i=0;i<w;++i) prefix[i+1]=prefix[i]+count[i];
        int peak=0, u=0, v=yc, best=0;
        for(int i=left;i<=right;++i) {
            int hits=prefix[i-x0+r+1]-prefix[i-x0-r];
            int ring=prefix[min(w,i-x0+2*r+1)]-prefix[max(0,i-x0-2*r)]-hits;
            // Penalise long runs on a coloured background. Use projected
            // diameter as a weak tie breaker only, never to generate disparity.
            int score=hits*8-ring*6-std::abs(i-x-10*r)*r;
            if(score>best) {best=score;peak=hits;u=i;}
        }
        if(peak<max(25,r*r/3)) continue;
        // Centroid refinement counts only supporting pixels. Reject diffuse
        // texture, cropped detections and long strips at a search boundary.
        int area=0,sx=0,sy=0,lx=0,hx=0,ly=0,hy=0;
        for(int pass=0;pass<2;++pass) {
            area=sx=sy=0;lx=640;hx=0;ly=480;hy=0;
            for(int j=max(y0,v-pad);j<=min(y1,v+pad);++j) {
                const unsigned char *m=mask+(j-y0)*w;
                for(int i=max(x0,u-pad);i<=min(x1,u+pad);++i) {
                    if(!m[i-x0] || (i-u)*(i-u)+(j-v)*(j-v)>pad*pad) continue;
                    ++area; sx+=i; sy+=j;
                    lx=min(lx,i); hx=max(hx,i); ly=min(ly,j); hy=max(hy,j);
                }
            }
            if(!area) break;
            u=(sx+area/2)/area;
            v=(sy+area/2)/area;
        }
        if(area<28 || area*2<r*r || area>5*r*r || u<left || u>right ||
           lx<=0 || hx>=639 || ly<=0 || hy>=479 || min(hx-lx,hy-ly)<r) continue;
        const int a=max(0,u-x0-2*r), b=min(w,u-x0+2*r+1);
        const int core=prefix[u-x0+r+1]-prefix[u-x0-r];
        if((prefix[b]-prefix[a]-core)*3>core*2) continue;
        out[0]=area;out[1]=sx;out[2]=sy;out[3]=lx;out[4]=ly;out[5]=hx;out[6]=hy;
    }
    return 0;
}
