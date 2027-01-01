// PianoMotion. The C ABI uses millimetres, degrees and seconds.
// Only this display projection scales translations by .42. Never use it for contact.
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <limits>
#include <cstring>

// Query a single printed target in the right eye of a leased R|L frame.
// The 14x14 reference is the green channel of a confirmed stereo fit.
// This is only a motion hint. No 2-D match can authorize a new plane.
extern "C" int paper_probe(const uint16_t *frame, const uint8_t *ref,
                            int cx, int cy, int radius) {
    if (!frame || !ref || radius<0 || radius>96 || cx<7 || cx>633 || cy<7 || cy>473)
        return -1;
    const int left=std::max(0,cx-7-radius), top=std::max(0,cy-7-radius);
    const int w=std::min(640,cx+7+radius)-left;
    const int h=std::min(480,cy+7+radius)-top;
    // Never walk mapped DDR repeatedly in the inner loop.
    uint8_t image[206*206];
    uint16_t line[206];
    for (int y=0;y<h;++y) {
        std::memcpy(line,frame+(top+y)*1280+left,w*sizeof(*line));
        for (int x=0;x<w;++x) image[y*w+x]=(line[x]>>5)&63;
    }
    const int step=radius>5 ? 3 : 1;
    int n=0, sum=0, sq=0;
    for (int y=0;y<14;y+=step) for (int x=0;x<14;x+=step) {
        const int a=ref[14*y+x];
        ++n; sum+=a; sq+=a*a;
    }
    const int variance=n*sq-sum*sum;
    if (variance<=n*n) return -1;
    double best=radius>5 ? .76*.76 : .72*.72;
    int result=-1;
    for (int j=0;j<=h-14;++j) for (int i=0;i<=w-14;++i) {
        int s=0,q=0,dot=0;
        for (int y=0;y<14;y+=step) {
            const uint8_t *p=image+(j+y)*w+i;
            for (int x=0;x<14;x+=step) {
                const int b=p[x];
                s+=b; q+=b*b; dot+=b*ref[y*14+x];
            }
        }
        int cov=n*dot-s*sum,var=n*q-s*s;
        if (cov>0 && var>n*n && double(cov)*cov>best*variance*var) {
            result=(top+j+7)*640+left+i+7;
            if (radius<=5) return result;
            best=double(cov)*cov/(double(variance)*var);
        }
    }
    return result;
}

namespace {
constexpr double rad = 3.14159265358979323846 / 180.;
const double lengths[][3]={{35,29,23},{43,25,18},{47,29,19},{44,27,18},{35,21,16}};
const double base[][3]={{-29,25,4},{-30,-33,0},{-10,-38,0},{10,-34,1},{29,-25,3}};
const double spread[]={-48,-10,-2,7,17};
const double curl[]={76,98,58};
double clamp(double b) { return std::max(0.,std::min(1.,b)); }
}

extern "C" void hand_fk(const double *bend, const double *measured, const double *rot,
                        const double *translation, double *p, double *screen) {
    p[0]=0; p[1]=46; p[2]=0;
    for (int i=0;i<5;++i) {
        const double b=clamp(bend[i]);
        double side=spread[i]*(1-.77*b)*rad, pitch=0;
        double *q=p+3*(1+4*i);
        std::copy(base[i],base[i]+3,q);
        for (int j=0;j<3;++j) {
            if (!i) {
                side=(-48+23*j+b*(73+20*j))*rad;
                pitch=(10+38*b-14*j*b+18*std::sin(180*rad*clamp(b/.56)))*rad;
            } else {
                // NaN means unavailable. A measured zero is a valid straight finger.
                const bool obs=i<=2 && std::isfinite(measured[i-1]);
                pitch+=rad*(obs ? (j==1 ? measured[i-1] : 0.) : curl[j]*b);
            }
            const double len=lengths[i][j];
            q[3]=q[0]+std::sin(side)*std::cos(pitch)*len;
            q[4]=q[1]-std::cos(side)*std::cos(pitch)*len;
            q[5]=q[2]+std::sin(pitch)*len;
            q+=3;
        }
    }
    for (int i=0;i<21;++i) {
        double v[3]={};
        for(int j=0;j<3;++j) {
            for(int k=0;k<3;++k) v[j]+=rot[3*j+k]*p[3*i+k];
            v[j]+=.42*translation[j];
        }
        double d=std::max(120.,460.+v[2]);
        screen[3*i]=460.*v[0]/d; screen[3*i+1]=460.*v[1]/d; screen[3*i+2]=v[2];
    }
}

// Correct the distal sticker towards the pad, then transform to the keyboard frame.
// x grows to the right, y away from player, z above paper. No rendered coordinates here.
extern "C" int pad_point(const double *xyz, const double *r, const double *origin,
                         double forward, double normal, double *out) {
    for(int i=0;i<9;++i) if(!std::isfinite(xyz[i])) return 0;
    if(xyz[2]<=0 || xyz[5]<=0 || xyz[8]<=0) return 0;
    double len=0;
    for(int j=0;j<2;++j) {
        double l2=0;
        for(int i=3*j;i<3*j+3;++i) {
            const double v=xyz[i+3]-xyz[i];
            l2+=v*v;
        }
        len=std::sqrt(l2);
        if (len<8 || len>100) return 0;
    }
    for (int i=0;i<3;++i) {
        out[i]=0;
        for(int k=0;k<3;++k)
            out[i]+=r[3*i+k]*(xyz[k+6]+forward*(xyz[k+6]-xyz[k+3])/len-origin[k]);
    }
    out[2]-=normal;
    return 1;
}

// One independent latch per finger. Events 1=down, 2=up, 3=tracking loss.
// An ambiguous contact consumes the stroke. Sliding into a valid key never retriggers.
struct Contact {
    int armed=0, key=-1, valid=0, pending=-1;
    double last=0, height=0;
    double contact_level=1e6;
    int lifted=0, relative=0;
};
extern "C" int contact_bytes() {return sizeof(Contact);}
extern "C" void init_contact(Contact *s) {*s=Contact{};}
// White key tails narrow where the five black keys overlap. Leave the same
// uncertainty band on both sides of each edge, including the black key front.
static int strike(double x, double y, const double *cfg, int whites=7) {
    const double w=cfg[0], margin=cfg[2], front=cfg[6], half=cfg[7];
    if(x<0 || x>=whites*w || y<0 || y>cfg[1]) return -1;
    const int octave=int(x/(7*w));
    x-=octave*7*w;
    const int base=12*octave;
    if(y>=front-margin) {
        static const int seams[]={1,2,4,5,6};
        for(int i=0;i<5;++i) {
            if(octave*7+seams[i]>=whites) break;
            const double delta=std::abs(x-cfg[8+i]);
            if(delta<=half+margin)
                return y>front+margin && delta<half-margin ? base+7+i : -1;
        }
    }
    const int n=int(x/w);
    const double local=x-w*n;
    return local>margin && local<w-margin ? base+n : -1;
}

// Distinct symbol so a stale seven-key library cannot silently score a new sheet.
static int contact(Contact *s, double now, const double *p, const double *cfg,
                   int *key, int skipped, bool orange, bool four=false, int whites=7) {
    // cfg: width, depth, seam margin, down, up, timeout (seconds),
    // black front, half-width and five centres, all measured in mm.
    *key=s->key;
    if (s->valid && now-s->last>cfg[5]) {
        *s=Contact{};
        if (*key>=0) return 3;
    }
    const int pending=s->pending;
    s->pending=-1;
    if (!p) {
        s->armed=0;
        s->lifted=0;
        s->relative=0;
        return 0;
    }
    // Four-finger capture can skip one source frame twice in succession.
    // The second actual sample must still be low in the very same key.
    const bool adjacent=(!skipped && now-s->last<=.022);
    const bool nextObserved=four && skipped && now-s->last>=.026 && now-s->last<=.036;
    const bool confirmed=pending>=0 && now>s->last && (adjacent || nextObserved);
    const bool downwards=s->valid && now>s->last && p[2]<s->height;
    // Orange pad height can read several mm below the fitted plane. Estimate
    // a local contact level from two neighbouring actual samples, never from
    // a single low outlier. Do not carry a lift through a missing frame.
    if (orange && s->key>=0 && !skipped && now>s->last && now-s->last<=.022) {
        const double pair=std::max(p[2],s->height);
        if (pair<=cfg[3]) s->contact_level=std::min(s->contact_level,std::max(-4.5,pair));
        const double threshold=std::max(cfg[3]+2.5,s->contact_level+7.5);
        s->lifted=p[2]>=threshold ? s->lifted+1 : 0;
    } else s->lifted=0;
    s->last=now; s->height=p[2]; s->valid=1;
    if(p[2]>=cfg[4] || s->lifted>=3) {
        s->armed=1;
        s->relative=p[2]<cfg[4];
        s->contact_level=1e6;
        s->lifted=0;
        if(s->key>=0) {s->key=-1; return 2;}
    } else if(p[2]<=cfg[3] && s->key<0) {
        bool ready=s->armed;
        s->armed=0;
        if(!confirmed && (!ready || !downwards)) return 0;
        const int n=strike(p[0],p[1],cfg,whites);
        if(n<0 || (confirmed && n!=pending)) return 0;
        // A one-frame hole across the threshold needs a second real
        // observation in the same key. No event on the gap itself.
        // After a low lift, reject a single noisy dip back across down_mm.
        // It must still be the same key in the very next measured sample.
        if((skipped || s->relative) && !confirmed) {s->pending=n; return 0;}
        s->relative=0;
        s->key=n; *key=n; return 1;
    } else if (s->relative && (confirmed || p[2]>=cfg[3]+2.5)) {
        // A rejected single dip is still the same hover. The next descent
        // will need two measured contacts again.
        s->armed=1;
    }
    return 0;
}
extern "C" int contact_sample12(Contact *s,double now,const double *p,const double *cfg,int *key,int skipped) {
    return contact(s,now,p,cfg,key,skipped,false);
}
extern "C" int contact_orange12(Contact *s,double now,const double *p,const double *cfg,int *key,int skipped) {
    return contact(s,now,p,cfg,key,skipped,true);
}
extern "C" int contact_four12(Contact *s,double now,const double *p,const double *cfg,int *key,int skipped) {
    return contact(s,now,p,cfg,key,skipped,true,true);
}
// C-based repeated pattern. Keep the original seven-white/five-black IDs in
// each octave. Latch and pending notes always include the octave index.
extern "C" int contact_wide(Contact *s,double now,const double *p,const double *cfg,
                            int *key,int skipped,int whites) {
    if(whites<1 || whites>52) return -1;
    return contact(s,now,p,cfg,key,skipped,true,true,whites);
}
extern "C" int contact_step12(Contact *s,double now,const double *p,const double *cfg,int *key) {
    return contact_sample12(s,now,p,cfg,key,0);
}
