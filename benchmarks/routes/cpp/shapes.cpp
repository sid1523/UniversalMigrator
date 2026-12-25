#include <algorithm>
#include <iostream>
#include <memory>
#include <string>
#include <vector>

class Shape {
public:
    virtual ~Shape() = default;
    virtual std::string name() const = 0;
    virtual int area() const = 0;
};

class Rect : public Shape {
public:
    Rect(int w, int h) : w_(w), h_(h) {}
    std::string name() const override { return "rect"; }
    int area() const override { return w_ * h_; }

private:
    int w_, h_;
};

class Square : public Rect {
public:
    explicit Square(int side) : Rect(side, side) {}
    std::string name() const override { return "square"; }
};

int main() {
    std::vector<std::unique_ptr<Shape>> shapes;
    shapes.push_back(std::make_unique<Rect>(3, 4));
    shapes.push_back(std::make_unique<Square>(5));
    shapes.push_back(std::make_unique<Rect>(1, 9));
    int largest = 0;
    for (const auto& shape : shapes) {
        std::cout << shape->name() << " " << shape->area() << "\n";
        largest = std::max(largest, shape->area());
    }
    std::cout << "largest " << largest << "\n";
}
