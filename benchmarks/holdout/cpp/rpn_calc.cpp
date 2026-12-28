#include <cstdint>
#include <iostream>
#include <sstream>
#include <string>
#include <vector>

static bool eval_rpn(const std::string& expr, int64_t& out, std::string& err) {
    std::istringstream iss(expr);
    std::string tok;
    std::vector<int64_t> st;
    while (iss >> tok) {
        if (tok == "+" || tok == "-" || tok == "*" || tok == "/") {
            if (st.size() < 2) {
                err = "underflow";
                return false;
            }
            int64_t b = st.back(); st.pop_back();
            int64_t a = st.back(); st.pop_back();
            if (tok == "/" && b == 0) {
                err = "div0";
                return false;
            }
            if (tok == "+") st.push_back(a + b);
            else if (tok == "-") st.push_back(a - b);
            else if (tok == "*") st.push_back(a * b);
            else st.push_back(a / b);
        } else {
            st.push_back(std::stoll(tok));
        }
    }
    if (st.size() != 1) {
        err = "arity";
        return false;
    }
    out = st.back();
    return true;
}

int main() {
    std::vector<std::string> tests = {
        "3 4 + 2 * 7 /",
        "10 6 9 3 + -11 * / * 17 + 5 +",
        "5 0 /",
        "4 +"
    };
    for (const auto& t : tests) {
        int64_t res = 0;
        std::string err;
        if (eval_rpn(t, res, err)) {
            std::cout << "ok:" << res << "\n";
        } else {
            std::cout << "err:" << err << "\n";
        }
    }
    return 0;
}
