#include "marker_display_zero_copy.hpp"
#include "../display_lite/font_rows.hpp"
ap_uint<8> font_row(unsigned char code,unsigned row) {
#pragma HLS INLINE
#pragma HLS BIND_STORAGE variable=FONT type=rom_1p impl=bram
 ap_uint<10> address=((ap_uint<10>)(code&127)<<3)|(ap_uint<3>)row;
 return FONT[address];
}
void marker_display_zero_copy(const ap_uint<64>* frames,hls::stream<VideoPixel>& output,
 const ap_uint<32> boxes[256],const ap_uint<32> text[640],const unsigned source_offsets[2],unsigned commit,unsigned& acknowledged) {
#pragma HLS INTERFACE m_axi port=frames offset=slave bundle=memory depth=2097152 max_read_burst_length=16 num_read_outstanding=2
#pragma HLS INTERFACE s_axilite port=frames bundle=control
#pragma HLS INTERFACE axis port=output
#pragma HLS INTERFACE s_axilite port=boxes bundle=control
#pragma HLS INTERFACE s_axilite port=text bundle=control
#pragma HLS INTERFACE s_axilite port=source_offsets bundle=control
#pragma HLS INTERFACE s_axilite port=commit bundle=control
#pragma HLS INTERFACE s_axilite port=acknowledged bundle=control
#pragma HLS INTERFACE s_axilite port=return bundle=control
 unsigned transaction=commit;
 ap_uint<1> bank=transaction&1;
 bool page=(transaction&2)!=0;
 ap_uint<32> local_boxes[128],local_text[320];
 ap_uint<17> shapes[1280],labels[1280];
#pragma HLS BIND_STORAGE variable=local_boxes type=ram_2p impl=bram
#pragma HLS BIND_STORAGE variable=local_text type=ram_1p impl=bram
#pragma HLS BIND_STORAGE variable=shapes type=ram_2p impl=bram
#pragma HLS BIND_STORAGE variable=labels type=ram_2p impl=bram
 for(ap_uint<8> i=0;i<128;++i){
#pragma HLS PIPELINE II=1
  local_boxes[i]=boxes[(ap_uint<9>(bank)<<7)|i];
 }
 for(ap_uint<9> i=0;i<320;++i){
#pragma HLS PIPELINE II=1
  local_text[i]=text[(bank?320:0)+i];
 }
 for(ap_uint<11> x=0;x<1280;++x){
#pragma HLS PIPELINE II=1
  shapes[x]=0;labels[x]=0;
 }
 // Snapshot address and annotations before ACK; prior frame DDR reads are complete.
 unsigned selected_offset=source_offsets[bank];
 const unsigned frame_offset=(selected_offset==0 || selected_offset==262144 || selected_offset==786432)?selected_offset:1048576;
 acknowledged=transaction;
 ap_uint<64> packed=0;
 ap_uint<64> row_pixels[320];
#pragma HLS BIND_STORAGE variable=row_pixels type=ram_1p impl=bram

 for(ap_uint<10> y=0;y<720;++y) {
  for(unsigned word=0;word<320;++word){
#pragma HLS PIPELINE II=1
   row_pixels[word]=frames[frame_offset+unsigned(y)*320+word];
  }
  if(page && y<656) {
   // A row is drawn serially. The normal pixel path has no 32-way comparator.
   for(ap_uint<6> i=0;i<32;++i) {
    ap_uint<9> base=ap_uint<9>(i)<<2;
    ap_uint<32> a=local_boxes[base],b=local_boxes[base+1],c=local_boxes[base+2],style=local_boxes[base+3];
    ap_uint<16> ax=a.range(15,0),ay=a.range(31,16),bx=b.range(15,0),by=b.range(31,16);
    ap_uint<16> centerx=c.range(15,0),centery=c.range(31,16);
    // The existing candidate selector limits width to 70; permit up to 128.
    bool enabled=style[31] && ax<=bx && ay<=by && bx<1280 && by<720 && centerx<1280 && centery<720 && bx-ax<128;
    if(enabled) {
     ap_uint<17> ink=(ap_uint<17>(1)<<16)|style.range(15,0);
     ap_uint<11> x0=ax,x1=bx,cx=centerx;
     if(y==ay || y==by) {
      for(ap_uint<11> x=x0;x<=x1;++x){
#pragma HLS PIPELINE II=1
       shapes[x]=ink;
      }
     } else if(y>=ay && y<=by) {shapes[x0]=ink;shapes[x1]=ink;}
     ap_uint<11> ymin=centery<5?ap_uint<11>(0):ap_uint<11>(centery-5);
     ap_uint<11> ymax=ap_uint<11>(centery)+5;
     if(y==centery) {
      ap_uint<11> lo=centerx<5?ap_uint<11>(0):ap_uint<11>(centerx-5);
      ap_uint<11> hi=centerx>1274?ap_uint<11>(1279):ap_uint<11>(centerx+5);
      for(ap_uint<11> x=lo;x<=hi;++x){
#pragma HLS PIPELINE II=1
       shapes[x]=ink;
      }
     } else if(y>=ymin && y<=ymax)shapes[cx]=ink;
     ap_uint<8> id=style.range(23,16);
     if(id>0 && id<100 && y>=centery && ap_uint<11>(y)<ap_uint<11>(centery)+8) {
      ap_uint<4> t=id>=90?9:id>=80?8:id>=70?7:id>=60?6:id>=50?5:id>=40?4:id>=30?3:id>=20?2:id>=10?1:0;
      ap_uint<4> u=ap_uint<8>(id)-((ap_uint<8>(t)<<3)+(ap_uint<8>(t)<<1));
      ap_uint<3> row=ap_uint<3>(y)-ap_uint<3>(centery);
      ap_uint<8> left=font_row('0'+t,row),right=font_row('0'+u,row);
      for(ap_uint<5> col=0;col<16;++col){
#pragma HLS PIPELINE II=1
       ap_uint<12> x=ap_uint<12>(cx)+7+col;
       ap_uint<3> bit=col.range(2,0);bool set=false;
       ap_uint<8> bits=col[3]?right:left;
       switch(bit){case 0:set=bits[4];break;case 1:set=bits[3];break;case 2:set=bits[2];break;case 3:set=bits[1];break;case 4:set=bits[0];break;default:break;}
       // Blank pixels erase older label ink, while leaving the shape plane.
       if(x<1280)labels[x]=set?ink:ap_uint<17>(0);
      }
     }
    }
   }
  }
  for(ap_uint<11> x=0;x<1280;++x) {
#pragma HLS PIPELINE II=1
   if((x&3)==0)packed=row_pixels[unsigned(x)>>2];
   VideoPixel pixel;pixel.data=packed>>(unsigned(x&3)*16);
   pixel.keep=3;pixel.strb=3;pixel.user=(x==0&&y==0);pixel.last=(x==1279);pixel.id=0;pixel.dest=0;
   ap_uint<17> shape=shapes[x],label=labels[x];
   shapes[x]=0;labels[x]=0;
   if(page) {
    if(shape[16])pixel.data=shape.range(15,0);
    if(label[16])pixel.data=label.range(15,0);
    if(y>=656) {
     ap_uint<6> fy=y-656;ap_uint<3> row=fy.range(5,3);ap_uint<8> col=x.range(10,3);
     ap_uint<11> cell=(ap_uint<11>(row)<<7)+(ap_uint<11>(row)<<5)+col;
     ap_uint<9> address=cell.range(10,2);ap_uint<5> shift=ap_uint<5>(cell.range(1,0))<<3;
     ap_uint<7> character=ap_uint<8>(local_text[address]>>shift)&127;
     ap_uint<8> bits=font_row(character,fy.range(2,0));
     bool ink=false;
     switch(ap_uint<3>(x.range(2,0))){case 0:ink=bits[4];break;case 1:ink=bits[3];break;case 2:ink=bits[2];break;case 3:ink=bits[1];break;case 4:ink=bits[0];break;default:break;}
     pixel.data=ink?ap_uint<16>(0xffff):ap_uint<16>(0);
    }
   }
   output.write(pixel);
  }
 }
}
