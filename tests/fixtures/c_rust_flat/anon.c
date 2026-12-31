#include <stdio.h>
typedef struct{int a;union{int i;float f;};struct{int p,q;};int z;}T;static T g={1,{2},{3,4},5},h={.f=1.5f,.z=9,.p=1};
int main(void){T t={1,2,3,4,5};printf("%d %d %d %d %d\n",t.a,t.i,t.p,t.q,t.z);printf("%d %d %d %d\n",g.i,g.p,g.q,g.z);printf("%g %d %d %d %s\n",h.f,h.z,h.p,h.a,__func__);T u[2]={[1]={.q=8}};printf("%d\n",u[1].q);return 0;}
