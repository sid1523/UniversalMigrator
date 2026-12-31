#include <iostream>
#include <string>
#include <vector>

struct Point {
    int x = 0;
    int y = 0;
};

struct Path {
    std::string label;
    std::vector<Point> points;
};

void moveAll(std::vector<Point>& pts, int dx) {
    for (auto& p : pts) p.x += dx;
}

int sumByValue(std::vector<Point> pts) {
    int s = 0;
    for (auto p : pts) {
        p.x *= 2;
        s += p.x + p.y;
    }
    pts.clear();
    return s;
}

Point shifted(Point p, int by) {
    p.x += by;
    p.y -= by;
    return p;
}

int main() {
    Path a{"first", {{1, 2}, {3, 4}}};
    Path b = a;
    b.label += "-copy";
    b.points[0].x = 100;
    b.points.push_back({5, 6});
    moveAll(a.points, 10);
    std::cout << a.label << " " << a.points.size() << " " << a.points[0].x << "\n";
    std::cout << b.label << " " << b.points.size() << " " << b.points[0].x << "\n";
    std::cout << sumByValue(a.points) << " " << a.points.size() << "\n";
    Point p = a.points[1];
    Point q = shifted(p, 7);
    p.y = -1;
    Point& r = a.points[1];
    r.y = 55;
    std::cout << p.x << "," << p.y << " " << q.x << "," << q.y << " " << a.points[1].y << "\n";
    std::vector<Point> saved = a.points;
    saved[0] = q;
    q.x = 0;
    std::cout << saved[0].x << " " << a.points[0].x << "\n";
    return 0;
}
