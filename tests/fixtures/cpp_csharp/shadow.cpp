#include <bits/stdc++.h>
int x=1; int f(int x){ { int x=5; x++; } for(int x=0;x<2;x++){ int y=x; ::x+=y; } int y=x; return y; } struct S{int x=3; int g(int x){ return this->x*10+x+::x; } int h(){ int y=x; { int x=8; y+=x; } return y+x; }}; int main(){ std::cout<<f(4)<<x; S s; std::cout<<s.g(2)<<s.h(); }
