// Local RGB565 rasterizer. No framebuffer device, DMA, FPGA or physical addresses.
#include <algorithm>
#include <cmath>
#include <cstdint>

extern "C" void hand_fk(const double*,const double*,const double*,const double*,double*,double*);

namespace {
using Color = std::uint16_t;
constexpr Color rgb(int h) {
    return Color(((h>>8)&0xf800) | ((h>>5)&0x07e0) | ((h>>3)&31));
}
constexpr Color ink=rgb(0x0b1423), body=rgb(0x7894b0), steel=rgb(0xa9c1d7);
constexpr int W=1280;
struct Pt { int x,y; };
struct Item { double z; int part,id; };

struct Brush {
    Color *dst;
    int left, x0=W,y0=720,x1=0,y1=0;
    Brush(Color* pixels,int panel):dst(pixels),left(panel) {}
    // Inclusive pixel span, exclusive damage bounds. Never paint outside the hand panel.
    void span(int y,int a,int b,Color c) {
        if(y<256 || y>=641) return;
        a=std::max(left,a);
        b=std::min(left+578,b);
        if (a>b) return;
        std::fill(dst+y*W+a,dst+y*W+b+1,c);
        x0=std::min(x0,a); y0=std::min(y0,y);
        x1=std::max(x1,b+1); y1=std::max(y1,y+1);
    }
    void rect(int x,int y,int w,int h,Color c) {
        for (int j=y;j<y+h;++j) span(j,x,x+w-1,c);
    }
    void disk(Pt p,int r,Color c) {
        int dx=r;
        for(int y=0;y<=r;++y) {
            while(dx*dx+y*y>r*r) --dx;
            span(p.y+y,p.x-dx,p.x+dx,c);
            if(y) span(p.y-y,p.x-dx,p.x+dx,c);
        }
    }
    // Convex polygons only. Accumulate edge intersections in fixed point.
    void fill(const Pt *v,int n,Color c) {
        int lo[160],hi[160];
        auto cmp=[](Pt a,Pt b){return a.y<b.y;};
        const int low=std::min_element(v,v+n,cmp)->y, high=std::max_element(v,v+n,cmp)->y;
        if(high-low>160) return;
        for(int y=low;y<high;++y) lo[y-low]=W,hi[y-low]=-1;
        for(int k=0;k<n;++k) {
            Pt a=v[k],b=v[(k+1)%n];
            if(a.y>b.y) std::swap(a,b);
            if(a.y==b.y) continue;
            int dx=(b.x-a.x)*65536/(b.y-a.y), x=a.x*65536+32768;
            for(int y=a.y;y<b.y;++y,x+=dx) {
                int i=y-low;
                lo[i]=std::min(lo[i],x>>16); hi[i]=std::max(hi[i],x>>16);
            }
        }
        for(int y=low;y<high;++y) span(y,lo[y-low],hi[y-low],c);
    }
    void bone(Pt a,Pt b,bool active,Color tint) {
        double h=std::hypot(a.x-b.x,a.y-b.y);
        if(h<1) return;
        double nx=(a.y-b.y)/h,ny=(b.x-a.x)/h;
        const int radius[]={11,9,5,2};
        const Color colors[]={ink,active?tint:steel,rgb(0x314964),active?tint:body};
        for(int j=0;j<4;++j) {
            int dx=std::lround(nx*radius[j]),dy=std::lround(ny*radius[j]);
            Pt v[]={{a.x+dx,a.y+dy},{a.x-dx,a.y-dy},{b.x-dx,b.y-dy},{b.x+dx,b.y+dy}};
            fill(v,4,colors[j]);
        }
    }
    void palm(Pt p,Color tint) {
        const Pt shape[]={{-60,-126},{-19,-139},{31,-129},{63,-110},{68,-63},{37,3},{-36,3},{-68,-39}};
        for(int s:{100,97,79,75}) {
            Pt v[8];
            for(int j=0;j<8;++j)
                v[j]={p.x+shape[j].x*s/100,p.y-68+(shape[j].y+68)*s/100};
            fill(v,8,s==100?ink:s==97?body:s==79?steel:rgb(0x233e58));
        }
        rect(p.x-26,p.y-69,53,5,tint);
        rect(p.x-38,p.y-13,77,28,ink);
        rect(p.x-36,p.y-11,73,24,rgb(0x37546b));
    }
};
}

// Only index and middle can have measurements. The remaining digits are model poses.
// x and y specify the visual fingertip anchor. They do not feed back into the detector.
extern "C" int render_hand565(Color* pixels,int role,int finger,int x,int y,
                               double index,double middle,int *dirty) {
    if(!pixels || !dirty || (finger!=2 && finger!=3) || (role!=0 && role!=1)) return 0;
    const int panel=role?654:48;
    if(x<panel || x>panel+578 || y<275 || y>601) return 0;
    const Color tint=role?rgb(0x46e0cf):rgb(0xffcb64);
    const double angles[]={index,middle}, bends[]={.015,.22,.23,.31,.32};
    const double rot[]={1,0,0,0,1,0,0,0,1}, shift[]={0,0,0};
    double model[63],p[63];
    hand_fk(bends,angles,rot,shift,model,p);
    Pt points[21];
    Item order[37];
    int count=0;
    const int anchor=12*finger;
    for(int i=0;i<21;++i) {
        int j=3*i;
        points[i]={x+int(std::lround((p[j]-p[anchor])*1.15)),
                   y+int(std::lround((p[j+1]-p[anchor+1])*1.15))};
        if(i && (i-1)%4) order[count++]={(p[j-1]+p[j+2])*.5,0,i};
        order[count++]={p[j+2]-5,1,i};
    }
    order[count++]={1,2,0};
    std::sort(order,order+count,[](Item a,Item b){
        if(a.z!=b.z) return a.z>b.z;
        if(a.part!=b.part) return a.part>b.part;
        return a.id>b.id;
    });
    Brush draw(pixels,panel);
    for(int j=0;j<count;++j) {
        int i=order[j].id;
        bool active=i && (i-1)/4+1==finger;
        Pt a=points[i];
        if(order[j].part==2) draw.palm(a,tint);
        else if(order[j].part==0) draw.bone(points[i-1],a,active,tint);
        else {
            draw.disk(a,13,ink);
            draw.disk(a,11,active?tint:body);
            draw.disk(a,6,rgb(0x294460));
            draw.disk({a.x-2,a.y-2},2,steel);
        }
    }
    draw.disk({x,y},19,ink);
    draw.disk({x,y},16,tint);
    dirty[0]=draw.x0; dirty[1]=draw.y0; dirty[2]=draw.x1; dirty[3]=draw.y1;
    return 1;
}
