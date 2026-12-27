#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
int main(void) {
uint8_t a=0x0f; uint8_t b=~a; int c=~a; uint32_t d=~0u; printf("%d %d %u %d\n",b,c,d,(uint8_t)(~a)>>4); uint16_t w=5; printf("%d %d %d\n",~w,-w,-a); signed char s=-128; int n=-s; printf("%d %d %d\n",n,-s,~s); if(~a==-16) puts("y");
return 0;
}
