"""Read-only snapshot of the stereo AXI-stream diagnostic counters.

Run on the board as root after loading the matching diagnostic bit/HWH and
setting the PL clock. This script does not configure the overlay or start capture.
"""
import time

from pynq import MMIO


CONTROL_BASE = 0x43C60000
REGISTERS = (
    (0x70, 'queued_pixels'),
    (0x74, 'queued_tuser'),
    (0x78, 'axis_handshakes'),
    (0x7C, 'axis_tuser_handshakes'),
    (0x80, 'parser_bytes'),
    (0x84, 'parser_headers'),
    (0x88, 'parser_rejects'),
)


def main():
    regs = MMIO(CONTROL_BASE, 0x1000)
    camera_gpio = MMIO(0x41200000, 0x1000)
    hardware_id = regs.read(0x00)
    capabilities = regs.read(0x04)
    if hardware_id != 0x4D495632 or capabilities != 0x20B:
        raise RuntimeError('V2 hardware mismatch: id=0x%08x caps=0x%08x' %
                           (hardware_id, capabilities))

    previous = None
    print('Read-only camera stream counters; capture is not started.', flush=True)
    for sample in range(11):
        values = [regs.read(offset) for offset, _ in REGISTERS]
        fields = ['%s=%u' % (name, value)
                  for (_, name), value in zip(REGISTERS, values)]
        camera1 = regs.read(0x50)
        camera2 = regs.read(0x54)
        line = regs.read(0x64)
        parser_line = regs.read(0x8C)
        parser_position = regs.read(0x90)
        parser_header_bytes_0 = regs.read(0x94)
        parser_header_bytes_1 = regs.read(0x98)
        input_fifo_status = regs.read(0x9C)
        fields.extend((
            'camera1_frames=%u' % ((camera1 >> 21) & 0x7FF),
            'camera1_lines=%u' % ((camera1 >> 11) & 0x3FF),
            'camera1_last_line_pclk=%u' % (camera1 & 0x7FF),
            'camera2_frames=%u' % ((camera2 >> 21) & 0x7FF),
            'camera2_lines=%u' % ((camera2 >> 11) & 0x3FF),
            'camera2_last_line_pclk=%u' % (camera2 & 0x7FF),
            'camera_init_status=0x%08x' % regs.read(0x58),
            'line_state=%u' % ((line >> 12) & 3),
            'line_index=%u' % (line & 0xFFF),
            'fifo1_bytes=%u' % regs.read(0x68),
            'fifo2_bytes=%u' % regs.read(0x6C),
            'camera_overflows=%u' % camera_gpio.read(0),
            'source_frames=%u' % camera_gpio.read(8),
            'parser_line_number=%u' % (parser_line & 0xFFFF),
            'parser_expected_line=%u' % ((parser_line >> 16) & 0xFFFF),
            'parser_byte_index=%u' % (parser_position & 0xFFF),
            'parser_line_valid=%u' % ((parser_position >> 12) & 1),
            'parser_header_bytes_0=0x%08x' % parser_header_bytes_0,
            'parser_header_bytes_1=0x%08x' % parser_header_bytes_1,
            'input_fifo_full=%u,%u' % (input_fifo_status & 1, (input_fifo_status >> 1) & 1),
            'input_fifo_dropped=%u,%u' % ((input_fifo_status >> 2) & 1, (input_fifo_status >> 3) & 1),
        ))
        if previous is not None:
            deltas = [(value - old) & 0xFFFFFFFF
                      for value, old in zip(values, previous)]
            fields.extend('%s_delta=%u' % (name, delta)
                          for (_, name), delta in zip(REGISTERS, deltas))
        print('sample=%d %s' % (sample, ' '.join(fields)), flush=True)
        previous = values
        if sample != 10:
            time.sleep(0.1)


if __name__ == '__main__':
    main()
