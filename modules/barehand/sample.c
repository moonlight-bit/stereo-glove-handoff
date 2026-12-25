// Copy only from the held, aligned 1280 x 480 RGB565 frame.
// gcc -O3 -fPIC -shared -mcpu=cortex-a9 -mfpu=neon sample.c -o sample.so
#include <arm_neon.h>
#include <stdint.h>
void extract565(const uint16_t *src, uint16_t *out, int step) {
    for (int y=0; y<480; y+=step) {
        const uint16_t *row = src + 1280*y;
        for (int x=0; x<1280; x+=16) {
            uint16x8_t a=vld1q_u16(row+x), b=vld1q_u16(row+x+8);
            if (step==2) {
                vst1q_u16(out,vuzpq_u16(a,b).val[0]);
                out+=8;
            } else {
                vst1q_u16(out,a);
                vst1q_u16(out+8,b);
                out+=16;
            }
        }
    }
}
