#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
int main(void) {
int n=5,s=0; while(n-->0) s+=n; printf("%d %d\n",n,s); char*t="abc"; int l=0; while(*t++) l++; printf("%d\n",l);
return 0;
}
