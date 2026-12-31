#include <stdio.h>
typedef struct K{unsigned long long type:3,n:61;union{struct K*c;char*s;}v;const char*key;}K;
int main(void){K k={2,100,{.s="x"},"key"};k.n++;k.n-=200;printf("%llu %d %d %s %s\n",(unsigned long long)k.n,(int)k.type,(int)sizeof k,k.v.s,k.key);printf("%d %ld\n",k.n>5,(long)(k.n&15));k.n=7;for(int i=0;i<(long)k.n;i++)putchar('a'+i);puts("");return 0;}
