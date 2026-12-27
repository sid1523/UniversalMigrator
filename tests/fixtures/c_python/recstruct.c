#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
typedef struct{double x,y;}V; static V add(V a,V b){V r; r.x=a.x+b.x; r.y=a.y+b.y; return r;} static void sc(V*v,double k){v->x*=k; v->y*=k;} int main(void){V a={1,2},b={3,4}; V c=add(a,b); sc(&c,2); V d=c; d.x=0; printf("%.1f %.1f %.1f %.1f\n",c.x,c.y,d.x,a.x); return 0;}
