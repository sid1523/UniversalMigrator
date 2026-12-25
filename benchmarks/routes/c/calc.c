#include <ctype.h>
#include <stdio.h>

typedef struct {
    const char *text;
    int pos;
} Parser;

static int expression(Parser *p);

static char peek(const Parser *p) { return p->text[p->pos]; }

static int factor(Parser *p) {
    if (peek(p) == '(') {
        p->pos++;
        int inner = expression(p);
        p->pos++;
        return inner;
    }
    int value = 0;
    while (isdigit((unsigned char)peek(p))) {
        value = value * 10 + (peek(p) - '0');
        p->pos++;
    }
    return value;
}

static int term(Parser *p) {
    int value = factor(p);
    while (peek(p) == '*') {
        p->pos++;
        value *= factor(p);
    }
    return value;
}

static int expression(Parser *p) {
    int value = term(p);
    while (peek(p) == '+' || peek(p) == '-') {
        char op = peek(p);
        p->pos++;
        int right = term(p);
        value = op == '+' ? value + right : value - right;
    }
    return value;
}

int main(void) {
    const char *sources[] = {"1+2*3", "(1+2)*3", "10-4-3", "2*(3+4)*5"};
    for (int i = 0; i < 4; i++) {
        Parser p = {sources[i], 0};
        printf("%s = %d\n", sources[i], expression(&p));
    }
    return 0;
}
