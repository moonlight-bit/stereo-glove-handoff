#pragma once
#include <ap_int.h>
#include <ap_axi_sdata.h>
#include <hls_stream.h>
using VideoPixel=ap_axiu<16,1,1,1>;
// Same 32-box, 160x8 text, bank/commit ABI as marker_display.
void marker_display_lite(hls::stream<VideoPixel>& input,hls::stream<VideoPixel>& output,
 const ap_uint<32> boxes[256],const ap_uint<32> text[640],unsigned commit,unsigned& acknowledged);
ap_uint<8> font_row(unsigned char code,unsigned row);
