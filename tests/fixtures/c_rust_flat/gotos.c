#include <stdio.h>
static int f(int n){int i=0,s=0;again:if(i>=n)goto done;for(int j=0;j<3;j++){if(j==2&&i==1)goto next;s+=i*j;}next:i++;goto again;done:return s;}
static void duff(char*to,const char*from,int n){int k=(n+7)/8;switch(n%8){case 0:do{*to++=*from++;case 7:*to++=*from++;case 6:*to++=*from++;case 5:*to++=*from++;case 4:*to++=*from++;case 3:*to++=*from++;case 2:*to++=*from++;case 1:*to++=*from++;}while(--k>0);}}
static int sw(int x){int r=0;switch(x){case 1:r++;case 2:r+=10;break;default:r=-1;case 5:r+=100;for(int i=0;i<4;i++){if(i==1)continue;if(i==3)break;r+=i;}break;case -3:{r=7;}}return r;}
int main(void){char b[32]={0};duff(b,"hello duff device!",18);printf("%d %s\n",f(5),b);for(int i=-4;i<7;i++)printf("%d ",sw(i));puts("");return 0;}
