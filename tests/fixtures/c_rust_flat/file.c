#include <stdio.h>
#define S(x) #x
int main(void){puts(__FILE__);printf("%d %s\n",__LINE__,S(a   +
  "b\n"  - '\'' ));return 0;}
