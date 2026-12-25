#include <cctype>
#include <iostream>
#include <map>
#include <sstream>
#include <string>

std::map<std::string, int> count_words(const std::string& text) {
    std::map<std::string, int> counts;
    std::istringstream in(text);
    std::string word;
    while (in >> word) {
        std::string clean;
        for (char c : word) {
            if (std::isalpha(static_cast<unsigned char>(c))) clean += static_cast<char>(std::tolower(c));
        }
        if (!clean.empty()) ++counts[clean];
    }
    return counts;
}

int main() {
    int total = 0;
    for (const auto& [word, n] : count_words("The quick fox. The lazy dog! A quick, quick end.")) {
        std::cout << word << ": " << n << "\n";
        total += n;
    }
    std::cout << "total " << total << "\n";
}
