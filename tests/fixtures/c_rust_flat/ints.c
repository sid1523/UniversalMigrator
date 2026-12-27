#include <stdio.h>
#include <stdint.h>
#include <limits.h>
enum E{A,B=5,C};enum N{M=-1,P};struct S{char c;short s;int i;char d;long long l;char t[3];};
static uint8_t inc(uint8_t x){return x+1;}static int g[3][4]={{1,2},{3,4,5,6},{7}};static char txt[2][6]={"abc","defgh"};
int main(void){unsigned char c=200;signed char s=(signed char)c;c+=100;printf("%d %d %d\n",c,s,inc(255));unsigned u=3;int n=-1;printf("%d %d %u\n",n<u,(long long)n<u,u-5);enum E e=A;printf("%d %d %d\n",(int)(e-1<0),C,(int)sizeof(struct S));enum N m=M;printf("%d\n",m<0);
 int64_t b=INT64_MIN;printf("%lld %llu\n",(long long)b,(unsigned long long)b);printf("%d %d %d %d\n",-7/2,-7%2,-7>>1,7&-2);uint16_t h=0xffff;h<<=1;printf("%u %d\n",h,~h);int s2=0;for(int i=0;i<3;i++)for(int j=0;j<4;j++)s2=s2*3+g[i][j];printf("%d %s %s\n",s2,txt[0],txt[1]);
 int(*row)[4]=g+1;printf("%d %d %d\n",(*row)[2],row[1][0],(int)(&g[2][1]-&g[0][0]));_Bool t=0.5;t|=0;printf("%d %d\n",t,!t+!0);float f=0.1f;double d=f;printf("%.10f %d %u\n",d,(int)-2.9,(unsigned)3e9);printf("%c%d\n",'a'+1,'\xff');int q=5;q=q++ + 1, q*=2;printf("%d %d\n",q,sizeof(int)-8>0);unsigned long long x=1;x<<=40;printf("%llu %d\n",x|1,(int)(x>>35));return 0;}
