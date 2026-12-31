#include <iostream>
#include <string>
#include <vector>
#include <map>
#include <algorithm>
#include <stdexcept>

struct Job {
    std::string name;
    int priority;
    int cost;
};

class Queue {
public:
    explicit Queue(int limit) : limit_(limit) {}

    void push(const Job& job) {
        if (static_cast<int>(jobs_.size()) >= limit_) {
            throw std::runtime_error("queue is full: " + job.name);
        }
        jobs_.push_back(job);
    }

    Job pop() {
        if (jobs_.empty()) throw std::out_of_range("empty");
        std::size_t best = 0;
        for (std::size_t i = 1; i < jobs_.size(); ++i) {
            if (jobs_[i].priority > jobs_[best].priority) best = i;
        }
        Job out = jobs_[best];
        jobs_.erase(jobs_.begin() + best);
        return out;
    }

    bool empty() const { return jobs_.empty(); }

private:
    int limit_;
    std::vector<Job> jobs_;
};

int main() {
    Queue q(3);
    q.push({"build", 2, 30});
    q.push({"test", 5, 12});
    q.push({"ship", 2, 7});
    try {
        q.push({"rest", 1, 1});
    } catch (const std::runtime_error& e) {
        std::cout << e.what() << "\n";
    }
    std::map<int, int> spent;
    while (!q.empty()) {
        Job j = q.pop();
        spent[j.priority] += j.cost;
        std::cout << j.name << " " << j.cost << "\n";
    }
    for (const auto& p : spent) {
        std::cout << p.first << "=" << p.second << "\n";
    }
    return 0;
}
