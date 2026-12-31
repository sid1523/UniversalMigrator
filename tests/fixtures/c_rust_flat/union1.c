#include <stdio.h>
#include <string.h>
#include <stdint.h>
union U { uint32_t u; float f; unsigned char b[4]; struct { uint16_t lo, hi; } h; };
typedef struct { int kind; union { double d; char *s; struct { int a, b; }; }; } V;
static V mk(double d){ V v; v.kind=1; v.d=d; return v; }
int main(void){ union U x; x.f=1.5f; printf("%08x %d %d %u %u\n",x.u,x.b[3],x.b[2],x.h.lo,x.h.hi);
 V a=mk(2.5), b={2,{.s="hey"}}; V c; c.a=3; c.b=4; printf("%g %s %d %d %d\n",a.d,b.s,c.a,c.b,(int)sizeof(V));
 V arr[3]={{1,{1.0}},{2,{2.0}}}; arr[2]=arr[1]; arr[1].d+=.5; printf("%g %g %g\n",arr[0].d,arr[1].d,arr[2].d);
 uint32_t w; float f=3.25f; memcpy(&w,&f,4); printf("%x\n",w); uint8_t *p=(uint8_t*)&w; printf("%d\n",p[3]); return 0; }
