#include <stdio.h>
typedef struct{double x,y;}V2;typedef struct{V2 a;int id[4];}Box;
static V2 add(V2 a,V2 b){a.x+=b.x;a.y+=b.y;return a;}static Box mk(int d){Box b;if(d==0){b=(Box){{1,2},{9,8,7,6}};return b;}b=mk(d-1);b.a=add(b.a,add(b.a,(V2){.y=d}));b.id[d&3]+=mk(0).id[1];return b;}
static int sum(const int*a){int s=0;for(;*a;a++)s+=*a;return s;}static void mod(Box b){b.id[0]=0;b.a.x=0;}
int main(void){Box b=mk(5);mod(b);printf("%g %g %d %d %d %d\n",b.a.x,b.a.y,b.id[0],b.id[1],b.id[2],b.id[3]);printf("%d\n",sum((int[]){1,2,3,0}));Box c=b,*p=&c;p->id[1]=1;printf("%d %d\n",b.id[1],c.id[1]);printf("%g\n",add(b.a,c.a).x);for(int i=0;i<3;i++){int k[2]={i};k[1]+=i*2;printf("%d,%d ",k[0],k[1]);}puts("");return 0;}
