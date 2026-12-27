#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
int g=3; int f(int g){ {int g=1; g++; if(g!=2) return 0;} return g; } int main(void){ {int g=9; g++; printf("%d ",g);} printf("%d %d\n",g,f(5)); g=4; printf("%d\n",g); return 0;}
