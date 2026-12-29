#include <iostream>
#include <limits>
#include <queue>
#include <utility>
#include <vector>

struct Edge {
    int to;
    int weight;
};

static std::vector<int> dijkstra(int n, const std::vector<std::vector<Edge>>& graph, int src) {
    const int INF = std::numeric_limits<int>::max() / 4;
    std::vector<int> dist(n, INF);
    dist[src] = 0;

    using Node = std::pair<int, int>;
    std::priority_queue<Node, std::vector<Node>, std::greater<Node>> pq;
    pq.push({0, src});

    while (!pq.empty()) {
        auto [d, u] = pq.top();
        pq.pop();
        if (d > dist[u]) continue;
        for (const auto& e : graph[u]) {
            if (dist[u] + e.weight < dist[e.to]) {
                dist[e.to] = dist[u] + e.weight;
                pq.push({dist[e.to], e.to});
            }
        }
    }
    return dist;
}

int main() {
    int n = 6;
    std::vector<std::vector<Edge>> g(n);
    auto add = [&](int u, int v, int w) {
        g[u].push_back({v, w});
        g[v].push_back({u, w});
    };
    add(0, 1, 7);
    add(0, 2, 9);
    add(0, 5, 14);
    add(1, 2, 10);
    add(1, 3, 15);
    add(2, 3, 11);
    add(2, 5, 2);
    add(3, 4, 6);
    add(4, 5, 9);

    auto dist = dijkstra(n, g, 0);
    for (int i = 0; i < n; i++) {
        if (i > 0) std::cout << " ";
        std::cout << dist[i];
    }
    std::cout << "\n";
    int total = 0;
    for (int d : dist) total += d;
    std::cout << "total=" << total << "\n";
    return 0;
}
