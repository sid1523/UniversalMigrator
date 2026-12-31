#include <bits/stdc++.h>
int main(){ std::vector<int> v{1}; auto f=[v]{return v.size();}; v.push_back(2); auto g=[&]{return v.size();}; std::cout<<f()<<g(); auto h=[v=std::move(v)]{return v.size();}; std::cout<<h()<<v.size(); }
