#include <bits/stdc++.h>
struct D{std::string n; D(std::string s):n(s){} ~D(){std::cout<<"~"<<n;}}; struct H{D a; D b; H():a("a"),b("b"){} ~H(){std::cout<<"H";}}; int main(){ {H h; std::cout<<"in";} auto p=std::make_unique<D>("p"); p.reset(); std::cout<<"."; p=std::make_unique<D>("q"); p=std::make_unique<D>("r"); std::cout<<"!";}
