#include <cctype>
#include <iostream>
#include <map>
#include <sstream>
#include <string>

static std::string trim(const std::string& s) {
    size_t start = 0;
    while (start < s.size() && std::isspace(static_cast<unsigned char>(s[start]))) {
        start++;
    }
    size_t end = s.size();
    while (end > start && std::isspace(static_cast<unsigned char>(s[end - 1]))) {
        end--;
    }
    return s.substr(start, end - start);
}

class IniConfig {
public:
    std::map<std::string, std::map<std::string, std::string>> sections;
    int skipped_lines = 0;

    void parse(const std::string& text) {
        std::istringstream iss(text);
        std::string line;
        std::string current = "default";
        while (std::getline(iss, line)) {
            std::string t = trim(line);
            if (t.empty() || t[0] == ';' || t[0] == '#') {
                skipped_lines++;
                continue;
            }
            if (t.front() == '[' && t.back() == ']') {
                current = trim(t.substr(1, t.size() - 2));
                continue;
            }
            size_t eq = t.find('=');
            if (eq == std::string::npos) {
                skipped_lines++;
                continue;
            }
            std::string key = trim(t.substr(0, eq));
            std::string val = trim(t.substr(eq + 1));
            if (val.size() >= 2 && val.front() == '"' && val.back() == '"') {
                val = val.substr(1, val.size() - 2);
            }
            sections[current][key] = val;
        }
    }

    std::string get(const std::string& sec, const std::string& key, const std::string& fallback) const {
        auto sit = sections.find(sec);
        if (sit == sections.end()) return fallback;
        auto kit = sit->second.find(key);
        return (kit == sit->second.end()) ? fallback : kit->second;
    }
};

int main() {
    std::string raw =
        "# sample config\n"
        "env = prod\n"
        "\n"
        "[server]\n"
        "host = \"127.0.0.1\"\n"
        "port = 8080\n"
        "host = 0.0.0.0\n"
        "; override wins\n"
        "[database]\n"
        "pool = 16\n"
        "url = postgres://db/app\n";

    IniConfig cfg;
    cfg.parse(raw);
    std::cout << "sections=" << cfg.sections.size() << " skipped=" << cfg.skipped_lines << "\n";
    std::cout << "env=" << cfg.get("default", "env", "none") << "\n";
    std::cout << "host=" << cfg.get("server", "host", "none") << "\n";
    std::cout << "port=" << cfg.get("server", "port", "0") << "\n";
    std::cout << "missing=" << cfg.get("server", "timeout", "30") << "\n";
    std::cout << "db_pool=" << cfg.get("database", "pool", "0") << "\n";
    return 0;
}
