#include <cctype>
#include <iostream>
#include <map>
#include <memory>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>
struct Expr { virtual ~Expr() = default; virtual double eval(const std::map<std::string, double>& env) const = 0; virtual std::string str() const = 0; };
using ExprPtr = std::unique_ptr<Expr>;
struct Num : Expr { double v; explicit Num(double v) : v(v) {} double eval(const std::map<std::string, double>&) const override { return v; } std::string str() const override { std::ostringstream o; o << v; return o.str(); } };
struct Var : Expr { std::string n; explicit Var(std::string n) : n(std::move(n)) {} double eval(const std::map<std::string, double>& env) const override { auto it = env.find(n); if (it == env.end()) throw std::runtime_error("unbound " + n); return it->second; } std::string str() const override { return n; } };
struct Bin : Expr { char op; ExprPtr l, r; Bin(char op, ExprPtr l, ExprPtr r) : op(op), l(std::move(l)), r(std::move(r)) {} double eval(const std::map<std::string, double>& env) const override { double a = l->eval(env), b = r->eval(env); switch (op) { case '+': return a + b; case '-': return a - b; case '*': return a * b; case '/': if (b == 0) throw std::domain_error("div0"); return a / b; } return 0; } std::string str() const override { return "(" + l->str() + " " + op + " " + r->str() + ")"; } };
class Parser { std::string s; size_t p = 0; char peek() { while (p < s.size() && std::isspace(static_cast<unsigned char>(s[p]))) p++; return p < s.size() ? s[p] : '\0'; } bool eat(char c) { if (peek() == c) { ++p; return true; } return false; }
 ExprPtr atom() { char c = peek(); if (eat('(')) { auto e = sum(); if (!eat(')')) throw std::invalid_argument("expected )"); return e; } if (std::isdigit(c)) { size_t b = p; while (p < s.size() && (std::isdigit(s[p]) || s[p] == '.')) p++; return std::make_unique<Num>(std::stod(s.substr(b, p - b))); } if (std::isalpha(c)) { std::string n; while (p < s.size() && std::isalnum(s[p])) n += s[p++]; return std::make_unique<Var>(n); } throw std::invalid_argument(std::string("unexpected '") + c + "'"); }
 ExprPtr term() { auto e = atom(); for (;;) { if (eat('*')) e = std::make_unique<Bin>('*', std::move(e), atom()); else if (eat('/')) e = std::make_unique<Bin>('/', std::move(e), atom()); else return e; } }
 ExprPtr sum() { auto e = term(); while (true) { char c = peek(); if (c != '+' && c != '-') break; ++p; auto r = term(); e = std::make_unique<Bin>(c, std::move(e), std::move(r)); } return e; }
public: explicit Parser(const std::string& t) : s(t) {} ExprPtr parse() { auto e = sum(); if (peek() != '\0') throw std::invalid_argument("trailing " + s.substr(p)); return e; } };
int main() { std::map<std::string, double> env{{"x", 3}, {"y", 0.5}}; std::string line; while (std::getline(std::cin, line)) { if (line.empty()) continue; try { auto e = Parser(line).parse(); std::cout << e->str() << " = " << e->eval(env) << "\n"; } catch (const std::invalid_argument& e) { std::cout << "syntax: " << e.what() << "\n"; } catch (const std::logic_error& e) { std::cout << "logic: " << e.what() << "\n"; } catch (const std::exception& e) { std::cout << "error: " << e.what() << "\n"; } } }
