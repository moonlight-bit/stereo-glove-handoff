#include "marker_display_lite.hpp"
#include <cassert>
#include <iostream>
void reference_display(hls::stream<VideoPixel>&,hls::stream<VideoPixel>&,const ap_uint<32>*,const ap_uint<32>*,unsigned,unsigned&);
static ap_uint<32> boxes[256],text[640];
static unsigned state=12345;
static unsigned random_u(){state=1664525*state+1013904223;return state;}
int main(){
 for(unsigned test=0;test<4;++test){
  for(unsigned i=0;i<32;++i){
   unsigned x=test==0?0:test==1?1200:random_u()%1190;
   unsigned y=test==0?0:test==1?650:random_u()%640;
   unsigned width=1+random_u()%70,height=1+random_u()%65;
   if(test==2){x=300;y=200;} // overlapping shapes and labels, preserve priority
   unsigned bank=test&1,base=bank*128+4*i;
   boxes[base]=x|(y<<16);boxes[base+1]=(x+width-1)|((y+height-1)<<16);
   boxes[base+2]=(x+width/2)|((y+height/2)<<16);
   boxes[base+3]=(i%5==0?0:0x80000000)|((1+random_u()%99)<<16)|(random_u()&65535);
  }
  for(unsigned i=0;i<640;++i)text[i]=random_u();
  hls::stream<VideoPixel> a,b,oa,ob;
  for(unsigned y=0;y<720;++y)for(unsigned x=0;x<1280;++x){
   VideoPixel v;v.data=(x+13*y)&65535;v.keep=3;v.strb=3;v.user=x==0&&y==0;v.last=x==1279;v.id=1;v.dest=1;a.write(v);b.write(v);
  }
  unsigned ack1=0,ack2=0,commit=(test<<2)|2|(test&1);
  marker_display_lite(a,oa,boxes,text,commit,ack1);reference_display(b,ob,boxes,text,commit,ack2);
  assert(ack1==commit&&ack2==commit&&a.empty()&&b.empty());
  for(unsigned i=0;i<1280*720;++i){auto l=oa.read(),r=ob.read();if(l.data!=r.data){std::cerr<<"mismatch test="<<test<<" x="<<i%1280<<" y="<<i/1280<<" actual="<<l.data<<" ref="<<r.data<<"\n";return 1;}
   assert(l.keep==r.keep&&l.strb==r.strb&&l.user==r.user&&l.last==r.last&&l.id==r.id&&l.dest==r.dest);
  }
  assert(oa.empty()&&ob.empty());
 }
 std::cout<<"PIXEL EQUIVALENCE PASS 4 full frames, 32 boxes, overlap/edges, both banks, text and sidebands\n";
}
