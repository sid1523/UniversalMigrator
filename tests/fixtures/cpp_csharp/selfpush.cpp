#include <bits/stdc++.h>
int main(){ std::vector<std::string> v{"a"}; for(int i=0;i<5;i++) v.push_back(v[0]+std::to_string(i)); v.push_back(v.back()); std::vector<std::vector<int>> w{{1}}; w.push_back(w[0]); w[1][0]=2; std::cout<<v.size()<<v.back()<<w[0][0]; }
