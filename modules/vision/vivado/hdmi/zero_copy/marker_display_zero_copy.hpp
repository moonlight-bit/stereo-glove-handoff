#pragma once
#include <ap_int.h>
#include <ap_axi_sdata.h>
#include <hls_stream.h>
using VideoPixel=ap_axiu<16,1,1,1>;
// D04 banked source offsets and annotations. Register ABI differs from D01.
void marker_display_zero_copy(const ap_uint<64>* frames,hls::stream<VideoPixel>& output,
 const ap_uint<32> boxes[256],const ap_uint<32> text[640],const unsigned source_offsets[2],unsigned commit,unsigned& acknowledged);
ap_uint<8> font_row(unsigned char code,unsigned row);
