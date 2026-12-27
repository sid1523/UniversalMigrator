#include <bits/stdc++.h>
struct T{int p,id; bool operator<(const T&o)const{return p<o.p;}}; int main(){ std::priority_queue<T> q; for(int i=0;i<60;i++) q.push({i*7%5,i}); while(!q.empty()){ std::cout<<q.top().id<<","; q.pop(); } }
