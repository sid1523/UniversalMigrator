#include <stdio.h>
#include <stdlib.h>
#include <errno.h>
int main(void){const char*t[]={"0x1F","0x1.8p3","-0x.8","0x1p-1074","0xffffffffffffffffff","0x","0xg","0x1p","1e","1e+","+.5e1x",".","-","infx","nan","0x1p99999","1e-310","  12.","-0"};for(int i=0;i<19;i++){char*e;errno=0;double d=strtod(t[i],&e);printf("%s %.17g %d\n",t[i],d!=d?0:d,(int)(e-t[i]));}return 0;}
