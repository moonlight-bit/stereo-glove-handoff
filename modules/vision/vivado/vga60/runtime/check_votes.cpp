// Compile separately from sparse_l.cpp with the same ARM flags.
#include "sparse_l.cpp"
#include <cstdio>
int main() {
#if defined(__ARM_NEON) && !defined(SCALAR_SCAN)
    uint16_t input[8];
    uint8_t result[8];
    for(int ch=0;ch<3;++ch)
        for(int p=0;p<65536;p+=8) {
            for(int i=0;i<8;++i) input[i]=p+i;
            vst1_u8(result,votes(input,ch));
            for(int i=0;i<8;++i) if(result[i]!=colour(input[i],ch)) return 1;
        }
    std::puts("PASS 3 x 65536 RGB565 votes");
    return 0;
#else
    std::puts("Requires ARM NEON");
    return 2;
#endif
}
