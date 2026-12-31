#include <iostream>
#include <string>
#include <vector>
#include <map>

class Poly {
    std::vector<int> c;
public:
    explicit Poly(const std::vector<int>& c) : c(c) {}
    int at(int x) const { int v = 0; for (int i = (int)c.size() - 1; i >= 0; --i) v = v * x + c[i]; return v; }
    Poly times(const Poly& o) const {
        std::vector<int> r(c.size() + o.c.size() - 1, 0);
        for (size_t i = 0; i < c.size(); ++i)
            for (size_t j = 0; j < o.c.size(); ++j) r[i + j] += c[i] * o.c[j];
        return Poly(r);
    }
    std::string text() const {
        std::string s;
        for (size_t i = 0; i < c.size(); ++i) { if (i) s += " + "; s += std::to_string(c[i]) + "x^" + std::to_string(i); }
        return s;
    }
};

int main() {
    Poly p({1, 2}), q({3, 0, 1});
    Poly r = p.times(q);
    std::cout << r.text() << "\n" << r.at(2) << " " << p.at(2) * q.at(2) << std::endl;
    std::map<std::string, int> ages;
    ages["zoe"] = 31; ages["abe"] = 7; ages["zoe"] += 1;
    for (const auto& e : ages) std::cout << e.first << "=" << e.second << "\n";
    return 0;
}
