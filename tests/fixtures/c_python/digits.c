#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
int main(void) {
char b[12]; int n=1234,i=0; do{b[i++]='0'+n%10; n/=10;}while(n); b[i]=0; for(int a=0,c=i-1;a<c;a++,c--){char t=b[a];b[a]=b[c];b[c]=t;} printf("%s %d\n",b,i);
return 0;
}
