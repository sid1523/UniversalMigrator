#include <bits/stdc++.h>
template <typename T> class Shared { T* p; int* n; public: explicit Shared(T* q) : p(q), n(new int(1)) {} Shared(const Shared& o) : p(o.p), n(o.n) { ++*n; } ~Shared() { if (--*n == 0) { std::cout << "free " << p->name << "\n"; delete p; delete n; } } T* operator->() const { return p; } T& operator*() const { return *p; } int uses() const { return *n; } };
struct Res { std::string name; };

int main() { Shared<Res> a(new Res{"r1"}); std::cout << a.uses(); { Shared<Res> b = a; b->name += "!"; std::cout << a.uses() << (*a).name << "\n"; } std::cout << a.uses() << "\n"; }
