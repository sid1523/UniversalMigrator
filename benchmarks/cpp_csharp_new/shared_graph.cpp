#include <iostream>
#include <map>
#include <memory>
#include <queue>
#include <string>
#include <vector>

struct Node {
    std::string name;
    std::vector<std::shared_ptr<Node>> next;
    bool seen = false;
    explicit Node(std::string n) : name(std::move(n)) {}
};

class Graph {
public:
    std::shared_ptr<Node> node(const std::string& name) {
        auto it = nodes_.find(name);
        if (it != nodes_.end()) return it->second;
        auto made = std::make_shared<Node>(name);
        nodes_[name] = made;
        return made;
    }
    void link(const std::string& a, const std::string& b) { node(a)->next.push_back(node(b)); }
    std::vector<std::string> bfs(const std::string& from) {
        std::vector<std::string> order;
        std::queue<std::shared_ptr<Node>> todo;
        todo.push(node(from));
        todo.front()->seen = true;
        while (!todo.empty()) {
            auto cur = todo.front();
            todo.pop();
            order.push_back(cur->name);
            for (auto& n : cur->next) {
                if (n->seen) continue;
                n->seen = true;
                todo.push(n);
            }
        }
        return order;
    }
private:
    std::map<std::string, std::shared_ptr<Node>> nodes_;
};

int main() {
    Graph g;
    g.link("a", "b");
    g.link("a", "c");
    g.link("b", "d");
    g.link("c", "d");
    g.link("d", "a");
    for (const auto& name : g.bfs("a")) std::cout << name << " ";
    std::cout << "\n" << g.node("d")->next.size() << " " << (g.node("a") == g.node("d")->next[0]) << "\n";
    return 0;
}
