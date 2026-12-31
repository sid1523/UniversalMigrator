#include <stdio.h>
#include <stdint.h>
typedef struct{uint32_t a:4,b:12,c:16;int d;}B;struct S{int x:3;int y:5;unsigned z:24;unsigned w:32;};
static B t[2]={{1,2,3,4},{15,4095,65535,-1}};
int main(void){B b={0};b.a=17;b.b=4000;b.c--;b.b+=200;printf("%u %u %u %d\n",b.a,b.b,b.c,(int)sizeof(B));printf("%d %d %d %d\n",t[1].a,t[1].b,t[1].c,t[0].b);struct S s;s.x=5;s.y=-7;s.z=0x1ffffff;s.w=0;s.w--;printf("%d %d %u %u %d\n",s.x,s.y,s.z,s.w,0);B*p=&b;if(p->a==1&&p->b++==104)printf("%d %d\n",p->b,p->a-2<0);return 0;}
