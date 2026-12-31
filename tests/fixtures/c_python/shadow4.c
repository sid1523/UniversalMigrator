#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
int main(void) {
int x=2,r=0; switch(x){case 1:{int x=8;r=x;break;} case 2:{int x=3;r+=x;} default: r+=x;} printf("%d %d\n",r,x); for(int j=0;j<2;j++); for(int j=5;j<6;j++)r+=j; printf("%d\n",r);
return 0;
}
