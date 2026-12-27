#include <iostream>
#include <stdexcept>
#include <string>
#include <utility>
template <typename T>
class List {
    struct Node { T value; Node* next; Node* prev; };
    Node* head_ = nullptr; Node* tail_ = nullptr; std::size_t size_ = 0;
public:
    List() = default;
    List(const List& o) { for (Node* n = o.head_; n != nullptr; n = n->next) push(n->value); }
    List& operator=(const List& o) { if (this != &o) { clear(); for (Node* n = o.head_; n; n = n->next) push(n->value); } return *this; }
    ~List() { clear(); }
    void push(const T& v) { Node* n = new Node{v, nullptr, tail_}; if (tail_) tail_->next = n; else head_ = n; tail_ = n; ++size_; }
    void clear() { while (head_) { Node* n = head_; head_ = head_->next; delete n; } tail_ = nullptr; size_ = 0; }
    T& operator[](std::size_t i) { Node* n = head_; while (i--) n = n->next; return n->value; }
    const T& front() const { if (!head_) throw std::runtime_error("empty"); return head_->value; }
    std::size_t size() const { return size_; }
    void reverse() { Node* c = head_; std::swap(head_, tail_); while (c) { std::swap(c->next, c->prev); c = c->prev; } }
};
struct Bst { int key; Bst* left = nullptr; Bst* right = nullptr; explicit Bst(int k) : key(k) {} };
Bst* insert(Bst* t, int k) { if (!t) return new Bst(k); if (k < t->key) t->left = insert(t->left, k); else if (k > t->key) t->right = insert(t->right, k); return t; }
Bst* removeMin(Bst* t, int& out) { if (!t->left) { out = t->key; Bst* r = t->right; delete t; return r; } t->left = removeMin(t->left, out); return t; }
int height(const Bst* t) { return t ? 1 + std::max(height(t->left), height(t->right)) : 0; }
void print(const Bst* t, std::ostream& os) { if (t == nullptr) return; print(t->left, os); os << t->key << ' '; print(t->right, os); }
void destroy(Bst*& t) { if (!t) return; destroy(t->left); destroy(t->right); delete t; t = nullptr; }
int main() {
    List<int> a; for (int i = 0; i < 5; ++i) a.push(i * i);
    List<int> b = a; b[0] = 99; a.reverse(); std::cout << a.front() << " " << b.front() << " " << a.size() << a[1] << "\n";
    List<std::string> s; try { s.front(); } catch (const std::exception& e) { std::cout << e.what() << "\n"; } s.push("x"); s[0] += "yz"; std::cout << s.front() << "\n";
    b = a; b.push(7); std::cout << a.size() << b.size() << "\n";
    Bst* root = nullptr; for (int k : {5, 2, 9, 1, 7, 5}) root = insert(root, k); print(root, std::cout); std::cout << height(root) << "\n"; int m = 0; root = removeMin(root, m); std::cout << m << " "; print(root, std::cout); destroy(root); std::cout << (root == nullptr) << "\n";
}
