#include <bits/stdc++.h>
struct P{int k,i;}; int main(){ std::vector<P> v; unsigned s=7; for(int i=0;i<500;i++){ s=s*1103515245+12345; v.push_back({(int)(s>>16)%10,i}); } std::sort(v.begin(),v.end(),[](const P&a,const P&b){return a.k<b.k;}); unsigned h=0; for(auto&p:v) h=h*31+p.i; std::cout<<h; }
