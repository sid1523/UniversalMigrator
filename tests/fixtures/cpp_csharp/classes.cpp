#include <iostream>
#include <memory>
#include <string>
#include <vector>
class Animal { protected: std::string name; int legs = 4; public: Animal(std::string n) : name(n) {} virtual ~Animal() = default; virtual std::string sound() const = 0; virtual void rename(const std::string& n) { name = n; } std::string who() const { return name + ":" + sound() + ":" + std::to_string(legs); } };
class Dog : public Animal { public: Dog(std::string n) : Animal(n + "D") {} std::string sound() const override { return "woof"; } };
class Puppy final : public Dog { int age = 1; public: explicit Puppy(int a) : Dog("pup"), age(a) { legs = 3; } std::string sound() const override { return Dog::sound() + std::string(age, '!'); } void rename(const std::string& n) override { Animal::rename(n + "?"); }  };
class Cat : public Animal { public: Cat() : Animal("cat") { ++count; } std::string sound() const override { return "meow"; } static int count; static int next() { return ++count; } };
int Cat::count = 10;
struct Guard { std::string n; int& depth; Guard(std::string n, int& d) : n(n), depth(d) { ++depth; std::cout << "[" << n; } ~Guard() { --depth; std::cout << n << "]"; } };
int work(int k, int& d) { Guard g("w", d); if (k == 0) return d; for (int i = 0; i < k; i++) { Guard h("i" + std::to_string(i), d); if (i == 1) break; } Guard z("z", d); if (k > 5) throw k; return d * 10; }
struct Counter { static int alive; int id; Counter() : id(++alive) {} Counter(const Counter& o) : id(o.id * 100) { ++alive; } Counter& operator=(const Counter& o) { id = o.id + 1; return *this; } };
int Counter::alive = 0;
struct Node { int v; std::unique_ptr<Node> next; Node(int v) : v(v) {} };
int main() {
    std::vector<std::unique_ptr<Animal>> zoo; zoo.push_back(std::make_unique<Dog>("rex")); zoo.emplace_back(new Puppy(2)); zoo.push_back(std::make_unique<Cat>());
    for (const auto& a : zoo) { a->rename("n"); std::cout << a->who() << " "; } std::cout << Cat::next() << Cat::count << "\n";
    int d = 0; std::cout << work(0, d) << "\n"; std::cout << work(3, d) << "\n"; try { work(6, d); } catch (int e) { std::cout << "c" << e << d << "\n"; }
    Counter a; Counter b = a; Counter c; c = b; std::cout << a.id << " " << b.id << " " << c.id << " " << Counter::alive << "\n";
    std::unique_ptr<Node> head; for (int i = 0; i < 4; i++) { auto n = std::make_unique<Node>(i); n->next = std::move(head); head = std::move(n); }
    for (Node* p = head.get(); p; p = p->next.get()) std::cout << p->v; std::cout << (head ? "y" : "n") << "\n";
    std::shared_ptr<Node> s1 = std::make_shared<Node>(5); auto s2 = s1; s2->v = 6; std::cout << s1->v << (s1 == s2) << "\n";
    Dog dd("sol"); Animal& ar = dd; ar.rename("q"); std::cout << dd.who() << "\n"; Animal* pp = &dd; if (auto* pd = dynamic_cast<Dog*>(pp)) std::cout << pd->sound(); std::cout << (dynamic_cast<Cat*>(pp) == nullptr) << "\n";
}
