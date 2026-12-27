#include <bits/stdc++.h>
int main(){ auto c=[](const std::pair<int,int>&a,const std::pair<int,int>&b){return a.first>b.first;}; std::priority_queue<std::pair<int,int>,std::vector<std::pair<int,int>>,decltype(c)> q(c); std::cout<<q.size(); }
