#include <bits/stdc++.h>
int main(){ int a=1,b=2; (a>b?a:b)=9; std::cout<<a<<b; std::vector<int> x{1},y{2,3}; auto& r=x.size()>y.size()?x:y; r.push_back(4); std::cout<<y.size(); auto z=true?x:y; z.push_back(1); std::cout<<x.size(); }
