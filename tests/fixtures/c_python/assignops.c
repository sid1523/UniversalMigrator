#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
int main(void) {
unsigned char a=250; a+=10; printf("%d ",a); a<<=1; printf("%d ",a); a-=20; printf("%d ",a); a*=30; printf("%d ",a); a/=7; a%=5; a|=8; a^=3; printf("%d\n",a); short s=1; s<<=15; printf("%d\n",s); unsigned u=1; u-=2; u/=3; printf("%u\n",u);
return 0;
}
