#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
int main(void) {
int a=5; printf("%d %d %d\n",-a%3,!a,!!a); a=~a&0xff; printf("%d\n",a); printf("%d\n",'a'+1); printf("%c%c\n",'a'+1,65); int x=INT32_MAX; unsigned y=(unsigned)x+1; printf("%u %d\n",y,(int)(y>>31));
return 0;
}
