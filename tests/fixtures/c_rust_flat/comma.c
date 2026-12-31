#include <stdio.h>
#include <string.h>
static int t(int*c,int r){(*c)++;return r;}
int main(void){int c=0;if(t(&c,0)&&t(&c,1))c+=100;if(t(&c,1)||t(&c,1))c+=10;int a=(t(&c,1),t(&c,7));printf("%d %d\n",c,a);int i,j;for(i=0,j=9;i<j;i++,j--);printf("%d %d\n",i,j);const char*s="x\0y";printf("%d %s\n",(int)strlen(s),s+2);int v[3]={1,2,3},*p=v;int k=*p+++*p;printf("%d %d\n",k,(int)(p-v));p[1]=p[0]=9;printf("%d%d%d\n",v[0],v[1],v[2]);do c--;while(c>5);printf("%d %d\n",c,!c?1:c>3?2:3);char*q="ab" "cd";while(*q)putchar(*q++-32);puts("");return 0;}
