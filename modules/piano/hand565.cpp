// CPU compositor for the fixed 1280x720 J6 memory surface. Source pixels
// contain RGB565 (bits 0..15) and coverage (0..32, bits 16..21).
#include <algorithm>
#include <cstdint>
#include <cstring>
#ifdef __ARM_NEON
#include <arm_neon.h>
#endif

namespace {
constexpr int W=1280, H=720;
using Pixel=std::uint16_t;
inline Pixel blend(Pixel a, unsigned b, unsigned coverage) {
    constexpr unsigned mask=0x07e0f81fu;
    unsigned d=(a|(unsigned(a)<<16))&mask;
    unsigned s=(b|(b<<16))&mask;
    unsigned result=(d+(((s-d)*coverage)>>5))&mask;
    return Pixel(result|(result>>16));
}

void scanline(Pixel* out,const unsigned* in,int count,int opacity) {
#ifdef __ARM_NEON
    // vld2 deinterleaves RGB565 and coverage. Blend in native channel
    // precision so the scalar and Cortex-A9 paths round identically.
    while (count>=8) {
        auto v=vld2q_u16(reinterpret_cast<const Pixel*>(in));
        auto bg=vld1q_u16(out);
        auto a=v.val[1];
        if (opacity<32) a=vrshrq_n_u16(vmulq_n_u16(a,opacity),5);
        auto m=vdupq_n_u16(31);
        auto blue=vmulq_u16(vandq_u16(v.val[0],m),a);
        auto green=vmulq_u16(vandq_u16(vshrq_n_u16(v.val[0],5),vdupq_n_u16(63)),a);
        auto red=vmulq_u16(vshrq_n_u16(v.val[0],11),a);
        auto inv=vsubq_u16(vdupq_n_u16(32),a);
        blue=vmlaq_u16(blue,vandq_u16(bg,m),inv);
        green=vmlaq_u16(green,vandq_u16(vshrq_n_u16(bg,5),vdupq_n_u16(63)),inv);
        red=vmlaq_u16(red,vshrq_n_u16(bg,11),inv);
        auto rg=vorrq_u16(vandq_u16(green,vdupq_n_u16(0x7e0)),
                          vandq_u16(vshlq_n_u16(red,6),vdupq_n_u16(0xf800)));
        vst1q_u16(out,vorrq_u16(rg,vshrq_n_u16(blue,5)));
        in+=8; out+=8; count-=8;
    }
#endif
    for (int j=0;j<count;++j) {
        unsigned v=in[j];
        if (v) out[j]=blend(out[j],v&65535u,((v>>16)*opacity+16)>>5);
    }
}

// 32 aligned strips of 40 pixels per scanline. Intersecting sprites and
// old/new silhouettes are copied to uncached VDMA memory at most once.
inline unsigned touched(int a,int b) {
    return (~0u<<(a/40)) & (~0u>>(31-(b-1)/40));
}
}

extern "C" void copy565(Pixel* dst,const Pixel* src,const unsigned* now,
                        const unsigned* old,const int* rect,int n) {
    unsigned rows[H];
    for (int y=0;y<H;++y) rows[y]=now[y]|(old?old[y]:0u);
    for (int i=0;i<n;++i,rect+=4) {
        unsigned bits=touched(rect[0],rect[2]);
        for (int y=rect[1];y<rect[3];++y) rows[y]|=bits;
    }
    for (int y=0;y<H;++y) {
        unsigned bits=rows[y];
        while (bits) {
            int left=__builtin_ctz(bits);
            unsigned holes=(~bits)&(~0u<<left);
            int right=holes?__builtin_ctz(holes):32;
            int start=y*W+left*40;
            std::memcpy(dst+start,src+start,(right-left)*40*sizeof(Pixel));
            if (!holes) break;
            bits&=~0u<<right;
        }
    }
}

// Skip long transparent runs inside the palm and around each finger.
constexpr int RUNS=8;
extern "C" void compile565(const unsigned* src,int w,int h,short* limits) {
    for (int y=0;y<h;++y,src+=w,limits+=2*RUNS) {
        int k=0;
        for (int x=0;x<w;++x) {
            if (!src[x]) continue;
            if (k && (k==RUNS || x-limits[2*k-1]<12)) limits[2*k-1]=short(x+1);
            else {
                limits[2*k]=short(x);
                limits[2*k+1]=short(x+1);
                ++k;
            }
        }
        if (k<RUNS) limits[2*k+1]=0;
    }
}

// Retarget a projected Shadow Hand finger between a pad and the palm.
// The pad stays fixed. A row-wise affine adjustment fits the proximal end
// to its knuckle. Blank top/bottom margins do not stretch the fingertip.
extern "C" int sprite565(Pixel* dst,const unsigned* src,int w,int h,int x,int y,
                         int opacity,int pad,int length,int dx,int dy,int* box,
                         const short* limits,unsigned* rows) {
    if (w<=0 || w>W || h<=0 || h>H || opacity<=0 || opacity>32 ||
        length<0 || length+dy<0 || (length && length+dy<16)) return 0;
    int x0=W,x1=0,y0=H,y1=0;
    int last=std::min(H-y,h+dy);
    for (int row=std::max(0,-y);row<last;++row) {
        int off=length?std::max(0,std::min(row-pad,length+dy)):0;
        int sx=x+(off?dx*off/(length+dy):0);
        int sy=row-(off?dy*off/(length+dy):0);
        int lo=std::max(0,-sx),hi=std::min(w,W-sx);
        if (lo>=hi || sy<0 || sy>=h) continue;
        auto in=src+sy*w;
        auto run=limits+sy*2*RUNS;
        auto out=dst+(y+row)*W;
        for (int i=0;i<RUNS && run[2*i+1];++i) {
            int a=std::max(lo,int(run[2*i])),b=std::min(hi,int(run[2*i+1]));
            if (b<=a) continue;
            scanline(out+(sx+a),in+a,b-a,opacity);
            if (rows) rows[y+row]|=touched(sx+a,sx+b);
        }
        x0=std::min(x0,sx+lo);
        x1=std::max(x1,sx+hi);
        y0=std::min(y0,y+row);
        y1=std::max(y1,y+row+1);
    }
    box[0]=x0; box[1]=y0; box[2]=x1; box[3]=y1;
    return x0<x1 && y0<y1;
}

extern "C" void light565(Pixel* dst,const std::uint8_t* ids,int key,int color,
                         int x0,int y0,int x1,int y1,unsigned* rows) {
    // Preserve highlights and the recesses around the accidentals.
    for (int y=y0;y<y1;++y) {
        unsigned k=key>7?15:6+unsigned((y-y0)*8/(y1-y0));
        int first=x1,last=x0;
        for (int x=x0;x<x1;++x) {
            int i=y*W+x;
            if (ids[i]!=key) continue;
            dst[i]=blend(dst[i],color,k);
            first=std::min(first,x);
            last=x+1;
        }
        if (rows && first<last) rows[y]|=touched(first,last);
    }
}
