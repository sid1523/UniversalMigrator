#include <stdio.h>
#include <string.h>
#include <stdlib.h>
static int rows[3][4];static int total(int(*p)[4],int n){int s=0;for(int i=0;i<n;i++)for(int j=0;j<4;j++)s+=p[i][j];return s;}
static char**split(char*s,int*n){char**r=NULL;*n=0;for(char*t=s;*t;){r=realloc(r,sizeof*r*(*n+1));r[(*n)++]=t;char*c=strchr(t,',');if(!c)break;*c=0;t=c+1;}return r;}
int main(int argc,char**argv){for(int i=0;i<3;i++)for(int j=0;j<4;j++)rows[i][j]=i+j;int(*e)[4]=&rows[1];printf("%d %d %d\n",total(rows,3),total(e,2),(int)(&rows[2]-e));char b[]="a,bc,def";int n;char**v=split(b,&n);for(int i=n-1;i>=0;i--)printf("%s ",v[i]);char***vv=&v;(*vv)[0]="zz";printf("%s %c %d\n",v[0],*(*(*vv+1)+1),argc);free(v);int*ps[3]={rows[0],rows[1],rows[2]};int**pp=ps;*++*pp=50;(*pp)++;printf("%d %d\n",rows[0][1],**pp);return argv[argc]!=NULL;}
