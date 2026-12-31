#include <stdio.h>
#include <stdlib.h>
#include <math.h>
#include <string.h>
typedef double(*op)(double,double);typedef struct{const char*n;op f;int prec;}O;
static double add(double a,double b){return a+b;}static double sub(double a,double b){return a-b;}
static const O ops[]={{"+",add,1},{"-",sub,1},{"^",pow,3},{"%",fmod,2}};static const char*const names[]={"zero","one","two",0};
static int (*table[2][2])(const char*,const char*)={{strcmp,0},{[1]=strcmp}};
static op pick(const char*n){for(size_t i=0;i<sizeof ops/sizeof*ops;i++)if(!strcmp(ops[i].n,n))return ops[i].f;return NULL;}
static int cmp(const void*a,const void*b){const int*x=a,*y=b;return(*x>*y)-(*x<*y);}
static int*where(int*a,int n){static int calls;calls++;return&a[(calls+n)%3];}
int main(void){printf("%g %g %g\n",pick("+")(1,2),pick("^")(2,10),(*pick("%"))(7.5,2));printf("%d %d\n",pick("?")==NULL,table[0][0]("a","b")<0);for(const char*const*p=names;*p;p++)printf("%s ",*p);
 int a[]={5,3,9,1,7};qsort(a,5,sizeof a[0],cmp);for(int i=0;i<5;i++)printf("%d ",a[i]);int k=7;int*f=bsearch(&k,a,5,sizeof*a,cmp);printf("%d\n",(int)(f-a));*where(a,1)=100;(*where(a,1))++;printf("%d %d %d\n",a[0],a[1],a[2]);return 0;}
