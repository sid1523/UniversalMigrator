#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
int main(void) {
int8_t c=100,d=100; int k=(int8_t)(c+d); printf("%d %d %d\n",c+d,(int8_t)(c+d),k); short s=30000,t=30000; printf("%d %d\n",(short)(s+t),(int16_t)(s*2)); int8_t e=c+d; printf("%d\n",e);
return 0;
}
