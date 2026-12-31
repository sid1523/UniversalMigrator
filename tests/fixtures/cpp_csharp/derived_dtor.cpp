#include <bits/stdc++.h>
struct A{virtual ~A(){std::cout<<"A";}}; struct B:A{~B()override{std::cout<<"B";}}; int main(){ A*p=new B; delete p; std::unique_ptr<A> q=std::make_unique<B>(); for(int i=0;i<2;i++){B b; if(i==0) continue; std::cout<<i;} }
