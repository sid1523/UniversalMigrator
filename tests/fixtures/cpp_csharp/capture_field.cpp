#include <bits/stdc++.h>
struct S{int n=1; std::function<int()> f(){ return [=]{ return n; }; } }; int main(){ S s; auto g=s.f(); s.n=9; std::cout<<g(); }
