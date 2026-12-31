#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
int main(void) {
unsigned a=1; int b=-1; long long c=-1; unsigned long long d=1; printf("%d %d %d %d\n",a>b,b<(long long)a,c<d,(unsigned char)b==255); size_t n=0; printf("%d\n",n-1>5);
return 0;
}
