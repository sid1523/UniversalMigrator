#include <stdio.h>
#include <stdarg.h>
#include <string.h>
static int sum(int n,...){va_list ap;va_start(ap,n);int s=0;while(n--)s+=va_arg(ap,int);va_end(ap);return s;}
static int fmt(char*b,size_t n,const char*f,...){va_list a,c;va_start(a,f);va_copy(c,a);int r=vsnprintf(NULL,0,f,c);va_end(c);vsnprintf(b,n,f,a);va_end(a);return r;}
static double mix(const char*t,...){va_list a;va_start(a,t);double r=0;for(;*t;t++)switch(*t){case'i':r+=va_arg(a,int);break;case'd':r+=va_arg(a,double);break;case's':r+=strlen(va_arg(a,char*));break;case'L':r+=va_arg(a,long long);}va_end(a);return r;}
int main(void){char b[12];printf("%d\n",sum(4,1,-2,3,sum(2,5,6)));int r=fmt(b,sizeof b,"%s-%05d-%.2f","ab",42,3.14159);printf("%s %d\n",b,r);printf("%g\n",mix("idsL",3,2.5,"four",1LL<<33));printf("%5.1f|%-6s|%+d|%c|%%|%lu|%llx|%hhd|%hd\n",2.25,"x",5,'q',7UL,255ULL<<32,300,70000);return 0;}
