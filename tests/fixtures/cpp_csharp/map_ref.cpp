#include <bits/stdc++.h>
int main(){std::map<int,std::string> m; auto& r=m[5]; r="x"; for(int i=0;i<50;i++) m[i%5]+="y"; r+="z"; std::cout<<m[5]<<m[0].size(); const auto it=m.find(5); m.erase(3); std::cout<<it->second<<m.size();}
