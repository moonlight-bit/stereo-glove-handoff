# Stereo camera diagnostic registers

This local diagnostic build preserves the existing V2 register map and adds
read-only words at unused offsets. Reads use the ingress controller at
`0x43c60000`; values are sampled in its 100 MHz clock domain.

| Offset | Meaning |
| --- | --- |
| `0x50` | Camera 1 packed timing counters |
| `0x54` | Camera 2 packed timing counters |
| `0x58` | Camera initialization and current synchronized pin levels |
| `0x5c` | Accepted pixel index of the first AXI-stream frame-format error |
| `0x60` | First error X coordinate and expected/observed AXI flags |
| `0x64` | Line-pair reader state and byte index |
| `0x68` | Camera 1 input FIFO queued-byte count |
| `0x6c` | Camera 2 input FIFO queued-byte count |
| `0x70` | RGB565 pixels accepted into the camera output FIFO |
| `0x74` | TUSER-marked pixels accepted into that FIFO |
| `0x78` | Camera AXI-stream handshakes |
| `0x7c` | TUSER-marked AXI-stream handshakes |

Each camera counter word is `{frame_count[10:0], completed_frame_lines[9:0],
last_HREF_PCLK_cycles[10:0]}`. The frame counter increments on a synchronized
VSYNC rising edge; the line count records HREF rising edges in the prior VSYNC
interval. PCLK cycles are counted in the camera's own PCLK domain and the
completed line count is synchronized back to `axis_clk` for MMIO reads. For the
current OV5640 setup, a complete interval should have about 720 lines and each
active RGB565 line about 1280 PCLK cycles. The 11-bit frame count wraps, so
compare it over short sampling intervals.

`0x58` bits are: bit 0/1 camera initialization done, bit 2 sensor reset
released, bits 3-5 camera 1 VSYNC/HREF/PCLK levels, and bits 6-8 camera 2
VSYNC/HREF/PCLK levels.

At `0x60`, bits 11:1 contain the first-error X coordinate; bits 15:12 are
`{expected_TUSER, observed_TUSER, expected_TLAST, observed_TLAST}`. The first
error pixel index is at `0x5c`. These two words clear when a new capture is
armed. Existing production offsets and the camera source-frame GPIO remain
unchanged.

At `0x64`, bits 13:12 encode the line-pair reader state (`0` wait for camera 1,
`1` read camera 1, `2` wait for camera 2, `3` read camera 2); bits 11:0 are the
byte index within the current line. `0x68` and `0x6c` expose the corresponding
input FIFO byte counts. The reader waits for 1282 queued bytes per camera line
before consuming it. The mux emits the whole camera 1 line (2-byte line number
plus 640 RGB565 pixels), then skips the first two bytes of the camera 2 line
and emits its 640 pixels. The parser therefore sees one combined row unit of
2 + 1280*2 = 2562 bytes; there is only one line-number header, from camera 1,
per combined row. `byte_index` in `0x64` is local to each camera input line and
resets at 1282. The parser uses this controller state/index to identify header
and pixel bytes, so it stays aligned to the actual mux boundaries.

The four stream counters at `0x70`–`0x7c` wrap modulo 2^32 and reset on PL
reset. They distinguish failure to form pixels from a stall between the camera
stream and its downstream AXI receiver. Capture them over a short interval so
wraps do not confuse the deltas.

The parser-specific counters at `0x80`–`0x90` count consumed bytes, parsed
headers and rejected headers, and expose the last line number / next expected
line (`0x8c`) plus byte index / line-valid state (`0x90`). These help separate
byte alignment problems from a line-number sequence mismatch.
Registers `0x94` and `0x98` retain the latest camera-1 line's first eight bytes
in byte order (byte 0 in bits 7:0, byte 7 in bits 31:24 of `0x98`).
Register `0x9c` reports the two camera input FIFO `full` levels in bits 0–1
and sticky write-while-full flags in bits 2–3. The flags clear on PL reset.
These are distinct from `camera_overflows`, which monitors the video output FIFO.

On the board, after loading the matching bit/HWH and setting the PL clock, run
`sudo python3 software/marker_ingress_v2/read_stream_counters.py` from the
bundle root. This script only reads MMIO; it does not load an overlay or start
capture. If `queued_pixels_delta` grows while `axis_handshakes_delta` stays
near zero, inspect downstream `TREADY`/VDMA state. If both grow similarly,
camera-to-AXI streaming is active; compare the two TUSER deltas to confirm frame
start markers reach the sink.
