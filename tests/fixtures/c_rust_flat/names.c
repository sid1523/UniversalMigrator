#include <stdio.h>
typedef struct{int type,match;}fn;static int start(int a){return a+1;}static int run(int m){return m*2;}static int Mem(void){return 3;}static int print(fn*self){return self->type+self->match;}
int arguments(void){return 4;}static int c_main(void){return 5;}
int main(void){fn impl={1,2};int STDIN=8;printf("%d %d %d %d %d %d %d\n",start(1),run(2),Mem(),print(&impl),arguments(),c_main(),STDIN);return 0;}
