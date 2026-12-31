#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
int main(void) {
unsigned char a=200,b=100; signed char c=(signed char)(a+b); a+=100; b-=101; short s=(short)40000; printf("%d %d %d %d %d %d %d\n",c,a,b,s,~a,a+b,a<<4);
return 0;
}
