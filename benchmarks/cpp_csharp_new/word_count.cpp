#include <algorithm>
#include <cctype>
#include <iostream>
#include <map>
#include <set>
#include <sstream>
#include <string>
#include <unordered_map>
#include <vector>

int main() {
    const std::string text = "The quick fox and the lazy dog and the end, The End.";
    std::string clean;
    for (char c : text) {
        if (std::isalpha(static_cast<unsigned char>(c))) clean += static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
        else clean.push_back(' ');
    }
    std::istringstream in(clean);
    std::string word;
    std::map<std::string, int> counts;
    std::unordered_map<char, int> initials;
    while (in >> word) {
        ++counts[word];
        initials[word[0]]++;
    }
    std::vector<std::pair<std::string, int>> order(counts.begin(), counts.end());
    std::sort(order.begin(), order.end(), [](const auto& a, const auto& b) {
        if (a.second != b.second) return a.second > b.second;
        return a.first < b.first;
    });
    for (const auto& [w, n] : order) std::cout << w << "=" << n << " ";
    std::cout << "\n";
    std::set<int> lengths;
    for (const auto& kv : counts) lengths.insert(static_cast<int>(kv.first.size()));
    for (int n : lengths) std::cout << n << " ";
    std::cout << initials['t'] << initials['e'] << " " << initials.count('z') << "\n";
    auto it = counts.find("lazy");
    if (it != counts.end()) counts.erase(it);
    std::cout << counts.size() << " " << counts.begin()->first << "\n";
    return 0;
}
