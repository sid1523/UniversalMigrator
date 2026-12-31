#include <iostream>
#include <vector>
#include <string>
#include <map>
#include <set>
#include <memory>
#include <algorithm>
#include <functional>
#include <stdexcept>
#include <iomanip>
#include <numeric>
#include <queue>
#include <stack>
#include <deque>
#include <optional>
#include <sstream>
#include <cstdint>
#include <cmath>
class Json { public: enum class Type { Null, Bool, Num, Str, Arr, Obj }; Json() = default; static Json parse(const std::string& s) { std::size_t i = 0; Json j = value(s, i); ws(s, i); if (i != s.size()) throw std::runtime_error("trailing at " + std::to_string(i)); return j; } std::string dump() const { switch (type) { case Type::Null: return "null"; case Type::Bool: return b ? "true" : "false"; case Type::Num: { std::ostringstream o; o << num; return o.str(); } case Type::Str: return "\"" + str + "\""; case Type::Arr: { std::string o = "["; bool first = true; for (const Json& j : arr) { if (!first) o += ","; first = false; o += j.dump(); } return o + "]"; } case Type::Obj: { std::string o = "{"; bool first = true; for (const auto& [k, v] : obj) { if (!first) o += ","; first = false; o += "\"" + k + "\":" + v.dump(); } return o + "}"; } } return ""; } const Json& operator[](const std::string& k) const { auto it = obj.find(k); if (it == obj.end()) throw std::out_of_range("no key " + k); return it->second; } const Json& operator[](std::size_t i) const { return arr.at(i); } std::size_t size() const { return type == Type::Arr ? arr.size() : obj.size(); } double number() const { return num; }
private: Type type = Type::Null; bool b = false; double num = 0; std::string str; std::vector<Json> arr; std::map<std::string, Json> obj; static void ws(const std::string& s, std::size_t& i) { while (i < s.size() && (s[i] == ' ' || s[i] == '\n')) ++i; } static void expect(const std::string& s, std::size_t& i, char c) { ws(s, i); if (i >= s.size() || s[i] != c) throw std::runtime_error(std::string("expected ") + c + " at " + std::to_string(i)); ++i; } static std::string text(const std::string& s, std::size_t& i) { expect(s, i, '"'); std::string o; while (i < s.size() && s[i] != '"') { if (s[i] == '\\') ++i; o.push_back(s[i++]); } expect(s, i, '"'); return o; }
static Json value(const std::string& s, std::size_t& i) { ws(s, i); Json j; if (i >= s.size()) throw std::runtime_error("eof"); if (s[i] == '{') { j.type = Type::Obj; ++i; ws(s, i); if (s[i] == '}') { ++i; return j; } while (true) { ws(s, i); std::string k = text(s, i); expect(s, i, ':'); j.obj[k] = value(s, i); ws(s, i); if (s[i] == ',') { ++i; continue; } expect(s, i, '}'); return j; } } if (s[i] == '[') { j.type = Type::Arr; ++i; ws(s, i); if (s[i] == ']') { ++i; return j; } for (;;) { j.arr.push_back(value(s, i)); ws(s, i); if (s[i] == ',') { ++i; continue; } expect(s, i, ']'); return j; } } if (s[i] == '"') { j.type = Type::Str; j.str = text(s, i); return j; } if (s.compare(i, 4, "true") == 0) { i += 4; j.type = Type::Bool; j.b = true; return j; } std::size_t start = i; while (i < s.size() && (std::isdigit(s[i]) || s[i] == '-' || s[i] == '.' || s[i] == 'e')) ++i; if (start == i) throw std::runtime_error("bad value"); j.type = Type::Num; j.num = std::stod(s.substr(start, i - start)); return j; } };
int main() { auto j = Json::parse("{\"b\": [1, 2.5, -3e2, true], \"a\": {\"x\": \"q\\\"z\"}, \"e\": [], \"n\": {}}"); std::cout << j.dump() << "\n" << j["b"][2].number() << j["b"].size() << j.size() << "\n"; Json c = j; for (const char* t : {"[1,", "{\"a\" 1}", "[] x", "?"}) { try { Json::parse(t); std::cout << "ok\n"; } catch (const std::runtime_error& e) { std::cout << e.what() << "\n"; } } try { c["zz"]; } catch (const std::out_of_range& e) { std::cout << e.what() << "\n"; } }
