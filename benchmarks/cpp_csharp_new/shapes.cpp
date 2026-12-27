#include <iostream>
#include <iomanip>
#include <memory>
#include <string>
#include <vector>

class Shape {
public:
    explicit Shape(std::string name) : name_(std::move(name)) {}
    virtual ~Shape() = default;
    virtual double area() const = 0;
    virtual std::string describe() const { return name_; }
    const std::string& name() const { return name_; }
private:
    std::string name_;
};

class Circle : public Shape {
public:
    explicit Circle(double r) : Shape("circle"), r_(r) {}
    double area() const override { return 3.14159265 * r_ * r_; }
private:
    double r_;
};

class Rect : public Shape {
public:
    Rect(double w, double h) : Shape("rect"), w_(w), h_(h) {}
    double area() const override { return w_ * h_; }
    std::string describe() const override {
        return Shape::describe() + (w_ == h_ ? " (square)" : "");
    }
private:
    double w_, h_;
};

int main() {
    std::vector<std::unique_ptr<Shape>> shapes;
    shapes.push_back(std::make_unique<Circle>(1.5));
    shapes.push_back(std::make_unique<Rect>(2, 3));
    shapes.push_back(std::make_unique<Rect>(4, 4));
    double total = 0;
    for (const auto& s : shapes) {
        std::cout << std::left << std::setw(16) << s->describe() << std::right
                  << std::setw(8) << std::fixed << std::setprecision(2) << s->area() << "\n";
        total += s->area();
    }
    std::cout << "total " << total << std::endl;
    return 0;
}
