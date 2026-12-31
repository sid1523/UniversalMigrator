#include <bits/stdc++.h>
int g=1; void f(const int& x){ g=5; std::cout<<x; } struct S{int v=1; void add(const int& x){ v+=x; v+=x; }}; int main(){ f(g); S s; s.add(s.v); std::cout<<s.v; std::string t="a"; auto h=[&t](const std::string& u){ t+="b"; std::cout<<u; }; h(t); }
