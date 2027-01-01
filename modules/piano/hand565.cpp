// CPU compositor for the fixed 1280x720 J6 memory surface. Source pixels
// contain RGB565 (bits 0..15) and coverage (0..32, bits 16..21).
#include <algorithm>
#include <cstdint>
#include <cstring>
#include <cmath>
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

// The body of the tracked hand translates as a unit. Split each run at
// its longest opaque span just once. Edge pixels still use normal blending.
extern "C" void prepare_palm565(const unsigned* src,int w,int h,
                                const short* limits,short* bands) {
    for (int y=0;y<h;++y,src+=w,limits+=2*RUNS,bands+=4*RUNS) {
        for (int i=0;i<RUNS;++i) {
            auto band=bands+4*i;
            int b=band[3]=limits[2*i+1];
            if (!b) break;
            int a=band[0]=limits[2*i];
            band[1]=band[2]=a;
            for (int j=a,start=a;j<b;++j) {
                if ((src[j]>>16)!=32) start=j+1;
                else if (j+1-start>band[2]-band[1]) {
                    band[1]=start;
                    band[2]=j+1;
                }
            }
        }
    }
}

extern "C" void palm565(Pixel* dst,const unsigned* src,const Pixel* solid,
                       int w,int h,int sx,int sy,const short* bands,unsigned* rows) {
    const int lo=std::max(0,-sx),hi=std::min(w,W-sx);
    for (int y=std::max(0,-sy);y<std::min(h,H-sy);++y) {
        auto band=bands+4*RUNS*y;
        auto out=dst+(y+sy)*W;
        for (int i=0;i<RUNS && band[3];++i,band+=4) {
            int a=std::max(lo,int(band[0])),b=std::min(hi,int(band[3]));
            if (a>=b) continue;
            int first=std::min(b,std::max(a,int(band[1])));
            int last=std::min(b,std::max(a,int(band[2])));
            if (first>a) scanline(out+(sx+a),src+y*w+a,first-a,32);
            if (last>first) std::memcpy(out+(sx+first),solid+y*w+first,(last-first)*sizeof(Pixel));
            if (last<b) scanline(out+(sx+last),src+y*w+last,b-last,32);
            rows[y+sy]|=touched(sx+a,sx+b);
        }
    }
}

// Rotate a complete articulated mesh about the MCP. Only its longitudinal
// projection changes with reach. Avoid shearing the fingertip and knuckle.
// Each of the seven moving digits owns one scratch image. The inverse
// transform is relative to the knuckle, so a translated finger can reuse
// its sampled rows. Only compute rows that are actually on the screen.
extern "C" void joint565(Pixel* dst,const unsigned* src,int w,int h,int ox,int oy,
                         int x,int y,int tx,int ty,int dx,int dy,int opacity,unsigned* rows,
                         unsigned* scratch,int stride,int* spans,int changed) {
    double l=std::hypot(tx,ty),d=std::hypot(dx,dy);
    if(l<1 || d<1 || opacity<1 || opacity>32 || stride<1)return;
    double ax=dx/d,ay=dy/d,bx=tx/l,by=ty/l;
    double scale=std::max(.78,std::min(1.20,d/l));
    int left=W,right=-W,top=H,bottom=-H;
    for(int i:{ox,ox+w})for(int j:{oy,oy+h}){
        double u=(i*bx+j*by)*scale,v=j*bx-i*by;
        int a=int(ax*u-ay*v),b=int(ay*u+ax*v);
        left=std::min(left,a-2);right=std::max(right,a+3);
        top=std::min(top,b-2);bottom=std::max(bottom,b+3);
    }
    if(right-left>stride || bottom-top>stride)return;
    if(changed)std::fill(spans,spans+2*stride,-1);
    if(x+right<=0 || x+left>=W)return;
    const int xx=std::lround(4096*(ax*bx/scale+ay*by));
    const int xy=std::lround(4096*(ay*bx/scale-ax*by));
    const int yx=std::lround(4096*(ax*by/scale-ay*bx));
    const int yy=std::lround(4096*(ay*by/scale+ax*bx));
    const int width=right-left;
    const int start=x+left;
    for(int j=std::max(96-y,top);j<std::min(H-y,bottom);++j){
        int* range=spans+2*(j-top);
        unsigned* line=scratch+stride*(j-top);
        if(range[0]<0){
            int u=xx*left+xy*j-4096*ox+2048;
            int v=yx*left+yy*j-4096*oy+2048;
            int a=width,b=0;
            for(int i=0;i<width;++i,u+=xx,v+=yx){
                unsigned p=0;
                if(unsigned(u>>12)<unsigned(w) && unsigned(v>>12)<unsigned(h))
                    p=src[(v>>12)*w+(u>>12)];
                line[i]=p;
                if(p){a=std::min(a,i);b=i+1;}
            }
            range[0]=a;range[1]=b;
        }
        int a=std::max(-start,range[0]),b=std::min(W-start,range[1]);
        if(a>=b)continue;
        scanline(dst+((y+j)*W+start+a),line+a,b-a,opacity);
        if(rows)rows[y+j]|=touched(start+a,start+b);
    }
}

// Fixed-position hand base and UI sprites.
extern "C" void tile565(Pixel* dst,const unsigned* src,int w,int h,int sx,int y,
                        int opacity,const short* limits,unsigned* rows) {
    if (w<=0 || w>W || h<=0 || h>H || opacity<=0 || opacity>32) return;
    const int lo=std::max(0,-sx),hi=std::min(w,W-sx);
    if (lo>=hi) return;
    for (int row=std::max(0,-y);row<std::min(H-y,h);++row) {
        auto in=src+row*w;
        auto run=limits+row*2*RUNS;
        auto out=dst+(y+row)*W;
        for (int i=0;i<RUNS && run[2*i+1];++i) {
            int a=std::max(lo,int(run[2*i])),b=std::min(hi,int(run[2*i+1]));
            if (b<=a) continue;
            scanline(out+(sx+a),in+a,b-a,opacity);
            if (rows) rows[y+row]|=touched(sx+a,sx+b);
        }
    }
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
