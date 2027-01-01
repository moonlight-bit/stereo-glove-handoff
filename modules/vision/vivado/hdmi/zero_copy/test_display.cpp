#include "marker_display_zero_copy.hpp"
#include <cassert>
#include <iostream>
static ap_uint<32> boxes[256],text[640];
static unsigned source_offsets[2]={0,262144};
static void frame(unsigned commit,bool draw,bool numbers=false) {
 hls::stream<VideoPixel> out;
 static ap_uint<64> frames[2097152];
 for(unsigned i=0;i<230400;++i){frames[i]=0x1234123412341234ULL;frames[262144+i]=0x5678567856785678ULL;frames[786432+i]=0x9abc9abc9abc9abcULL;frames[1048576+i]=0xdef0def0def0def0ULL;}
 unsigned ack=0;marker_display_zero_copy(frames,out,boxes,text,source_offsets,commit,ack);assert(ack==commit);
 const unsigned char a[7]={14,17,17,31,17,17,17};
 for(unsigned y=0;y<720;++y)for(unsigned x=0;x<1280;++x){
  auto p=out.read();unsigned offset=source_offsets[commit&1];unsigned expected=offset==0?0x1234:offset==262144?0x5678:offset==786432?0x9abc:0xdef0;
  if(draw){
   if((x>=10&&x<=30&&(y==10||y==30))||(y>=10&&y<=30&&(x==10||x==30))||(y==20&&x>=15&&x<=25)||(x==20&&y>=15&&y<=25))expected=0xf800;
   if(numbers && x>=27 && x<43 && y>=20 && y<27){
    const unsigned char one[7]={4,12,4,4,4,4,14},two[7]={14,17,1,2,4,8,31};
    unsigned col=(x-27)%8;const unsigned char* digit=x<35?one:two;
    if(col<5 && (digit[y-20]&(1<<(4-col))))expected=0xf800;
   }
   if(y>=656)expected=(y<663&&x<5&&(a[y-656]&(1<<(4-x))))?0xffff:0;
  }else if(commit&2){if(y>=656)expected=0;}
  assert(p.data==expected);assert(p.keep==3&&p.strb==3);assert(bool(p.user)==(x==0&&y==0));assert(bool(p.last)==(x==1279));
 }
 assert(out.empty());
}
int main(){
 boxes[128]=10|(10<<16);boxes[129]=30|(30<<16);boxes[130]=20|(20<<16);boxes[131]=0x8000f800;
 text[320]='A';
 frame(0,false);frame(7,true);frame(10,false);
 boxes[131]=0x800cf800;frame(15,true,true);
 source_offsets[0]=786432;frame(18,false);
 source_offsets[1]=0xffffffff;frame(23,true,true);
 std::cout<<"DISPLAY PASS raw, shapes, text, bank update, metadata and frame length\n";
}
