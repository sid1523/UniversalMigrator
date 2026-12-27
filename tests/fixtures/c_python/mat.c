#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
int main(void) {
int m[2][3]={{1,2,3},{4}}; int*r=m[1]; r[2]=50; r[0]+=1; printf("%d %d %d\n",m[1][0],m[1][2],r[1]);
return 0;
}
