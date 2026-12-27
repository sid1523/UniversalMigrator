#include <stdio.h>
static int x=1;static int f(void){static int n=10;static const char*names[]={"a","b"};n++;return n+(names[n&1][0]);}
struct T{int v;};int main(void){int x=2;{int x=3;{extern int printf(const char*,...);printf("%d ",x);}struct T{char c[3];}t;printf("%d ",(int)sizeof t);typedef char x_t;enum{Q=9};x_t k=Q;printf("%d ",k);}printf("%d %d %d ",x,f(),(int)sizeof(struct T));for(int x=0;x<2;x++){int x=5;x++;printf("%d ",x);}int m=0,start=3,run=4,fp=5,ret=6,list=7;m+=start+run+fp+ret+list;printf("%d\n",m);return 0;}
