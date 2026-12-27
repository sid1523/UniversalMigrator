#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
int main(void) {
uint8_t a=200,b=100; printf("%d %d %d %d %d %d\n",a+b,a*b,b-a,a|b,a>>1,a/b); int s=a+b; long long t=a*b; if(a+b>255) puts("big"); int8_t c=100,d=100; printf("%d %d\n",c+d,(int8_t)(c+d)); uint16_t w=65535; printf("%d %u\n",w+1,(unsigned)w*w); a=a+b; printf("%d %d %lld\n",a,s,t); uint8_t v[2]={255,1}; printf("%d %d\n",v[0]+v[1],(v[0]+v[1])/2); a=255; a++; printf("%d\n",a);
return 0;
}
