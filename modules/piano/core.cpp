// PianoMotion. The C ABI uses millimetres, degrees and seconds.
// Only this display projection scales translations by .42. Never use it for contact.
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <limits>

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
    int armed=0, key=-1, valid=0;
    double last=0, height=0;
};
extern "C" int contact_bytes() {return sizeof(Contact);}
extern "C" void init_contact(Contact *s) {*s=Contact{};}
// White key tails narrow where the five black keys overlap. Leave the same
// uncertainty band on both sides of each edge, including the black key front.
static int strike(double x, double y, const double *cfg) {
    const double w=cfg[0], margin=cfg[2], front=cfg[6], half=cfg[7];
    if(x<0 || x>=7*w || y<0 || y>cfg[1]) return -1;
    if(y>=front-margin) {
        for(int i=0;i<5;++i) {
            const double delta=std::abs(x-cfg[8+i]);
            if(delta<=half+margin)
                return y>front+margin && delta<half-margin ? 7+i : -1;
        }
    }
    const int n=int(x/w);
    const double local=x-w*n;
    return local>margin && local<w-margin ? n : -1;
}

// Distinct symbol so a stale seven-key library cannot silently score a new sheet.
extern "C" int contact_step12(Contact *s, double now, const double *p, const double *cfg,
                              int *key) {
    // cfg: width, depth, seam margin, down, up, timeout (seconds),
    // black front, half-width and five centres, all measured in mm.
    *key=s->key;
    if (s->valid && now-s->last>cfg[5]) {
        *s=Contact{};
        if (*key>=0) return 3;
    }
    if (!p) {
        s->armed=0;
        return 0;
    }
    const bool downwards=s->valid && now>s->last && p[2]<s->height;
    s->last=now; s->height=p[2]; s->valid=1;
    if(p[2]>=cfg[4]) {
        s->armed=1;
        if(s->key>=0) {s->key=-1; return 2;}
    } else if(p[2]<=cfg[3] && s->key<0) {
        bool ready=s->armed;
        s->armed=0;
        if(!ready || !downwards) return 0;
        const int n=strike(p[0],p[1],cfg);
        if(n<0) return 0;
        s->key=n; *key=n; return 1;
    }
    return 0;
}
