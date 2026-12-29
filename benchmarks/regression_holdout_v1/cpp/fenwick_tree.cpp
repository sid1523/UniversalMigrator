#include <cstdint>
#include <iostream>
#include <vector>

class FenwickTree {
public:
    explicit FenwickTree(int n) : n_(n), bit_(n + 1, 0) {}

    void add(int idx, int64_t delta) {
        for (int i = idx + 1; i <= n_; i += i & -i) {
            bit_[i] += delta;
        }
    }

    int64_t prefix(int idx) const {
        int64_t sum = 0;
        for (int i = idx + 1; i > 0; i -= i & -i) {
            sum += bit_[i];
        }
        return sum;
    }

    int64_t range_sum(int l, int r) const {
        return prefix(r) - (l > 0 ? prefix(l - 1) : 0);
    }

    int find_kth(int64_t k) const {
        int pos = 0;
        int step = 1;
        while ((step << 1) <= n_) step <<= 1;
        for (; step > 0; step >>= 1) {
            if (pos + step <= n_ && bit_[pos + step] < k) {
                k -= bit_[pos + step];
                pos += step;
            }
        }
        return pos;
    }

private:
    int n_;
    std::vector<int64_t> bit_;
};

int main() {
    FenwickTree ft(10);
    int vals[10] = {3, 2, 1, 6, 5, 4, 7, 1, 2, 9};
    for (int i = 0; i < 10; i++) {
        ft.add(i, vals[i]);
    }
    std::cout << "sum0_4=" << ft.range_sum(0, 4) << " sum3_7=" << ft.range_sum(3, 7) << "\n";
    ft.add(2, 10);
    ft.add(6, -3);
    std::cout << "after=" << ft.range_sum(0, 9) << " sum2_6=" << ft.range_sum(2, 6) << "\n";
    std::cout << "kth10=" << ft.find_kth(10) << " kth25=" << ft.find_kth(25) << "\n";
    return 0;
}
