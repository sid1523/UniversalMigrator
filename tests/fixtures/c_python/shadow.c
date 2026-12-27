#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
int main(void) {
int x=1; {int x=2; x++; printf("%d ",x);} for(int x=5;x<6;x++)printf("%d ",x); printf("%d\n",x);
return 0;
}
