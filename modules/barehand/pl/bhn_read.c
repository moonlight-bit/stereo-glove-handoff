#include <stdint.h>

// MMIO base is the PYNQ-owned 4 KiB ingress mapping, not a physical pointer.
// One read after each index write. AXI-Lite is accessed as Device memory.
void bhn_read(volatile uint32_t *regs, uint32_t *out) {
    for(uint32_t i=0;i<300;i++) {
        regs[0x8c / 4] = i;
        __asm__ volatile ("dmb sy" ::: "memory");
        out[i] = regs[0x90 / 4];
    }
}
