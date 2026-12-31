#include <stdio.h>
#include <math.h>
#include <errno.h>
#include <stdlib.h>
int main(void){double r[11];int e[11];volatile double z=0;
#define T(i,x) errno=0;r[i]=x;e[i]=errno;
/* on Windows it depends on the C library whether pow sets errno */
#define U(i,x) errno=0;r[i]=x;e[i]=sizeof(long)==8?errno:0;
T(0,exp(1000+z))T(1,exp(-1000+z))T(2,log(z))T(3,log(z-1))T(4,sqrt(z-1))U(5,pow(10+z,400))T(6,pow(z-8,.3))U(7,pow(10+z,-400))T(8,acos(2+z))T(9,strtod("1e999",0))T(10,strtod("1e-400",0))
for(int i=0;i<11;i++)printf("%d %g %d\n",i,isnan(r[i])?0:r[i],e[i]);return 0;}
