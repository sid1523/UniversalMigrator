#include <stdio.h>
#include <stdint.h>
struct S{char n[10];struct{short a[3];}in[2];double*p;int fl[];};static int g[3][4];typedef int M[2][5];
int main(void){struct S s,*q=&s;M m;char*t[7];printf("%d %d %d %d %d %d\n",(int)sizeof g,(int)sizeof g[0],(int)sizeof g[0][0],(int)sizeof(*g),(int)sizeof s.n,(int)sizeof q->in[0].a);
printf("%d %d %d %d %d %d %d\n",(int)sizeof(struct S),(int)sizeof*q,(int)sizeof m,(int)sizeof*m,(int)sizeof t,(int)sizeof*t,(int)sizeof"abc");printf("%d %d %d %d\n",(int)sizeof(char),(int)sizeof('a'),(int)sizeof(1.f),(int)sizeof(s.n+1));printf("%d %d\n",(int)sizeof(uint8_t[3][2]),(int)sizeof(&g[1]));return 0;}
