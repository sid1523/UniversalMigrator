#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
int main(void) {
int m[3][2]={{1,2},{3,4},{5,6}}; for(int i=0;i<3;i++){int*r=m[i]; r[0]*=2;} printf("%d %d %d\n",m[0][0],m[1][0],m[2][0]); int s=0; for(int i=0;i<3;i++){const int*r=m[i]; s+=r[0]*r[1];} printf("%d\n",s);
return 0;
}
