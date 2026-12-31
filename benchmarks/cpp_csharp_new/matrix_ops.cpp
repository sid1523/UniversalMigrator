#include <iostream>
#include <vector>

class Matrix {
public:
    Matrix(int rows, int cols, long long fill = 0) : rows_(rows), cols_(cols), data_(rows * cols, fill) {}
    long long& operator()(int r, int c) { return data_[r * cols_ + c]; }
    long long operator()(int r, int c) const { return data_[r * cols_ + c]; }
    Matrix operator*(const Matrix& o) const {
        Matrix out(rows_, o.cols_);
        for (int i = 0; i < rows_; ++i)
            for (int j = 0; j < o.cols_; ++j)
                for (int k = 0; k < cols_; ++k) out(i, j) += (*this)(i, k) * o(k, j);
        return out;
    }
    Matrix& operator+=(const Matrix& o) {
        for (size_t i = 0; i < data_.size(); ++i) data_[i] += o.data_[i];
        return *this;
    }
    bool operator==(const Matrix& o) const { return rows_ == o.rows_ && cols_ == o.cols_ && data_ == o.data_; }
    friend std::ostream& operator<<(std::ostream& os, const Matrix& m) {
        for (int i = 0; i < m.rows_; ++i) {
            for (int j = 0; j < m.cols_; ++j) os << (j ? " " : "") << m(i, j);
            os << "\n";
        }
        return os;
    }
private:
    int rows_, cols_;
    std::vector<long long> data_;
};

Matrix power(Matrix base, unsigned n) {
    Matrix result(2, 2);
    result(0, 0) = result(1, 1) = 1;
    while (n) {
        if (n & 1) result = result * base;
        base = base * base;
        n >>= 1;
    }
    return result;
}

int main() {
    Matrix f(2, 2, 1);
    f(1, 1) = 0;
    std::cout << power(f, 10) << power(f, 50);
    Matrix g = f;
    g += f;
    std::cout << g << (g == f) << (f == power(f, 1)) << "\n";
    return 0;
}
