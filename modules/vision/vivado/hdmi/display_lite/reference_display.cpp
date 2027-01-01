#include "marker_display_lite.hpp"
#include "../hls_display/font_data.hpp"
ap_uint<8> reference_font_row(unsigned char code,unsigned row) {
#pragma HLS INLINE
    ap_uint<64> glyph=GLYPHS[code & 127];
    return (glyph >> (row*8)).range(7,0);
}
void reference_display(hls::stream<VideoPixel>& input,hls::stream<VideoPixel>& output,
 const ap_uint<32> boxes[256],const ap_uint<32> text[640],unsigned commit,unsigned& acknowledged) {
#pragma HLS INTERFACE axis port=input
#pragma HLS INTERFACE axis port=output
#pragma HLS INTERFACE s_axilite port=boxes bundle=control
#pragma HLS INTERFACE s_axilite port=text bundle=control
#pragma HLS INTERFACE s_axilite port=commit bundle=control
#pragma HLS INTERFACE s_axilite port=acknowledged bundle=control
#pragma HLS INTERFACE s_axilite port=return bundle=control
 unsigned transaction=commit;
 unsigned bank=transaction&1;
 bool page=(transaction&2)!=0;
 ap_uint<32> local_boxes[32][4];
#pragma HLS ARRAY_PARTITION variable=local_boxes complete dim=0
 ap_uint<32> local_text[320];
 for(unsigned i=0;i<128;++i) {
#pragma HLS PIPELINE II=1
    local_boxes[i/4][i%4]=boxes[bank*128+i];
 }
 for(unsigned i=0;i<320;++i) {
#pragma HLS PIPELINE II=1
    local_text[i]=text[bank*320+i];
 }
 acknowledged=transaction;
 VideoPixel first;
 do {first=input.read();} while(!first.user);
 for(unsigned y=0;y<720;++y) {
  for(unsigned x=0;x<1280;++x) {
#pragma HLS PIPELINE II=1
   VideoPixel pixel=(x==0 && y==0)?first:input.read();
   ap_uint<16> rgb=pixel.data;
   if(page) {
    ap_uint<8> label_id=0;
    ap_uint<5> label_col=0;
    ap_uint<3> label_row=0;
    ap_uint<16> label_color=0;
    for(unsigned i=0;i<32;++i) {
#pragma HLS UNROLL
     ap_uint<32> a=local_boxes[i][0],b=local_boxes[i][1],c=local_boxes[i][2],style=local_boxes[i][3];
     unsigned x0=a.range(15,0),y0=a.range(31,16),x1=b.range(15,0),y1=b.range(31,16);
     unsigned cx=c.range(15,0),cy=c.range(31,16);
     int dx=int(x)-int(cx),dy=int(y)-int(cy);
     bool rect=(x>=x0 && x<=x1 && (y==y0 || y==y1)) || (y>=y0 && y<=y1 && (x==x0 || x==x1));
     bool cross=(dx>=-5 && dx<=5 && dy==0) || (dy>=-5 && dy<=5 && dx==0);
     ap_uint<8> id=style.range(23,16);
     if(style[31] && (rect || cross)) rgb=style.range(15,0);
     if(style[31] && x>=cx+7 && x<cx+23 && y>=cy && y<cy+8 && id>0 && id<100) {
      label_id=id;label_col=x-cx-7;label_row=y-cy;label_color=style.range(15,0);
     }
    }
    if(label_id!=0) {
     unsigned char digit=label_col<8 ? '0'+label_id/10 : '0'+label_id%10;
     ap_uint<8> row=reference_font_row(digit,label_row);
     unsigned col=label_col%8;
     if(col<5 && row[4-(col<5?col:0)])rgb=label_color;
    }
    if(y>=656) {
      unsigned cell=((y-656)/8)*160+x/8;
      unsigned char ch=(local_text[cell/4] >> ((cell%4)*8)).range(7,0);
      ap_uint<8> bits=reference_font_row(ch,(y-656)%8);
      unsigned col=x%8;
      rgb=(col<5 && bits[4-(col<5?col:0)])?ap_uint<16>(0xffff):ap_uint<16>(0);
    }
   }
   pixel.data=rgb;output.write(pixel);
  }
 }
}
