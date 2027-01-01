// A leased RGB565 pair is 1280x480. Keep every fourth row and column.
// The exact same colour filter can be built for desktop regression checks.
#include <stdint.h>
#ifdef __ARM_NEON
#include <arm_neon.h>
#endif
enum {W=80, H=60, STRIDE=2*W};
void decimate(const uint16_t *p, uint16_t *out) {
    for (int y=0; y<480; y+=4) {
        const uint16_t *row = p + y*1280;
#ifdef __ARM_NEON
        for (int x=0; x<1280; x+=32) {
            uint16x8x4_t a = vld4q_u16(row+x);
            vst1q_u16(out,a.val[0]);
            out+=8;
        }
#else
        for (int x=0;x<1280;x+=4) *out++=row[x];
#endif
    }
}

// 0 and 255 only. Replicating an edge yields a neutral border for min/max.
static void morph(const uint8_t *in, uint8_t *out, int grow){
    for(int y=0;y<H;y++){
        const uint8_t *p=in+y*STRIDE, *a=y?p-STRIDE:p, *b=y+1<H?p+STRIDE:p;
        uint8_t r[W+2];
        if(grow){
            for(int i=0;i<W;i++)r[i+1]=a[i]|b[i]|p[i];
            r[0]=r[1]; r[W+1]=r[W];
            for(int i=0;i<W;i++)out[i]=r[i]|r[i+1]|r[i+2];
        }else{
            for(int i=0;i<W;i++)r[i+1]=a[i]&b[i]&p[i];
            r[0]=r[1]; r[W+1]=r[W];
            for(int i=0;i<W;i++)out[i]=r[i]&r[i+1]&r[i+2];
        }
        out+=STRIDE;
    }
}
static void clean(uint8_t *result, uint8_t *scratch){
    morph(result,scratch,0); morph(scratch,result,1);
    morph(result,scratch,1); morph(scratch,result,0);
}
// RPS1 supplies a raw 0/255 image instead of two calls to eye().
void finish_mask(uint8_t *result, uint8_t *scratch){
    clean(result,scratch);
    clean(result+W,scratch+W);
}
// Average each group of 2x2 decimated pixels, then a 3x3 box in the
// reduced domain. Keeping the first rounding matches OpenCV INTER_AREA.
static void eye(const uint16_t *input, uint8_t *result, uint8_t *scratch){
    uint16_t line[3][3*W];
    for(int y=-1;y<=H;y++){
        int yy = y<0?0:(y>=H?H-1:y);
        const uint16_t *p=input+yy*(4*STRIDE), *p2=p+2*STRIDE;
        uint16_t *dest=line[(y+1)%3];
        uint16_t row[3][W+2];
        for(int i=0;i<W;i++){
            unsigned a=p[2*i],b=p[2*i+1],c=p2[2*i],d=p2[2*i+1];
            row[0][i+1]=((a&31)+(b&31)+(c&31)+(d&31))*2;
            row[1][i+1]=((a>>5)&63)+((b>>5)&63)+((c>>5)&63)+((d>>5)&63);
            row[2][i+1]=((a>>11)+(b>>11)+(c>>11)+(d>>11))*2;
        }
        for(int c=0;c<3;c++){
            uint16_t *q=row[c];
            q[0]=q[1];q[W+1]=q[W];
            for(int i=0;i<W;i++)dest[c*W+i]=q[i]+q[i+1]+q[i+2];
        }
        if(y<1)continue;
        uint8_t *o=result+(y-1)*STRIDE;
        uint16_t v[3*W];
        for(int i=0;i<3*W;i++)v[i]=(line[0][i]+line[1][i]+line[2][i]+4u)/9u;
        // The lowest fifth includes the tabletop. Require stronger red chroma there.
        const int min_cr=y-1>=48?136:133;
        for(int i=0;i<W;i++){
            int b=v[i],g=v[W+i],r=v[2*W+i];
            int l=(4899*r+9617*g+1868*b+8192)>>14;
            int cr=128+(((r-l)*11682+8192)>>14);
            int cb=128+(((b-l)*9241+8192)>>14);
            o[i]=(l>=40 && l<=254 && cr>=min_cr && cr<=168 && cb>=75 && cb<=131)?255:0;
        }
    }
    if (scratch) clean(result,scratch);
}
// Diagnostic reference before morphology. Never write to PL registers here.
void reference_mask(const uint16_t *p, uint8_t *out){
    eye(p,out,0);
    eye(p+2*W,out+W,0);
}
void segment_half(const uint16_t *p, uint8_t *out, uint8_t *tmp){
    eye(p,out,tmp);
    eye(p+2*W,out+W,tmp+W);
}
// Squared L2 over each 20x16 silhouette plus its five geometry scalars.
// Keep float32 accumulation in NEON; the reference uses numpy.float32.
void distances(const float *item, const float *templates, float *out, int n) {
    for(int k=0;k<n;k++,templates+=325) {
        float sum=0;
        int j=0;
#ifdef __ARM_NEON
        float32x4_t a=vdupq_n_f32(0),b=vdupq_n_f32(0);
        for(;j<320;j+=8){
            float32x4_t x=vsubq_f32(vld1q_f32(item+j),vld1q_f32(templates+j));
            float32x4_t y=vsubq_f32(vld1q_f32(item+j+4),vld1q_f32(templates+j+4));
            a=vmlaq_f32(a,x,x); b=vmlaq_f32(b,y,y);
        }
        float32x4_t s=vaddq_f32(a,b);
        float32x2_t t=vadd_f32(vget_low_f32(s),vget_high_f32(s));
        sum=vget_lane_f32(t,0)+vget_lane_f32(t,1);
#endif
        for(;j<325;j++) {
            float d=item[j]-templates[j]; sum+=d*d;
        }
        out[k]=sum;
    }
}

// Unpack the 300 little-endian words into NumPy bool bytes. The
// left/right boundary bisects the third word in each 160-bit row.
uint32_t unpack_rps1(const uint32_t *words, uint8_t *mask) {
    uint32_t counts=0;
    for (int y=0;y<H;y++) {
        for (int side=0;side<2;side++) {
            uint32_t bits=0;
            for (int x=0;x<W;x++) {
                int i=y*STRIDE+side*W+x;
                uint8_t b=(words[i>>5]>>(i&31))&1u;
                mask[i]=b;
                bits+=b;
            }
            counts+=bits<<(side*16);
        }
    }
    return counts;
}

#ifdef __arm__
// MMIO base is the PYNQ-owned 4 KiB ingress mapping, not a physical pointer.
// One read after each index write. AXI-Lite is accessed as Device memory.
void read_rps1(volatile uint32_t *regs, uint32_t *out) {
    for(uint32_t i=0;i<300;i++) {
        regs[0x8c / 4] = i;
        __asm__ volatile ("dmb sy" ::: "memory");
        out[i] = regs[0x90 / 4];
    }
}
#endif
