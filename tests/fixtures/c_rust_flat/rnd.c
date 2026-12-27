#include <stdio.h>
#include <stdlib.h>
int main(void){for(int i=0;i<5;i++)printf("%d ",rand());srand(42);for(int i=0;i<400;i++)rand();printf("%d %d\n",rand(),RAND_MAX);char*e;long v=strtol("  -77x",&e,10);printf("%ld %s %lu\n",v,e,strtoul("99999999999",0,10));return 0;}
