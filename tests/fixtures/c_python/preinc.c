#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
int main(void) {
int a[4]={1,2,3,4}; int i=0; int x=a[++i]; int y=a[i]; i--; printf("%d %d %d\n",x,y,i); a[2]++; ++a[3]; printf("%d %d\n",a[2],a[3]);
return 0;
}
