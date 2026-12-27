#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>
typedef enum { T_NUM, T_OP, T_END } kind_t;
typedef struct { kind_t kind; double num; char op; } Token;
typedef struct { const char *src; size_t pos; Token cur; } Parser;
static void advance(Parser *p) { while (isspace((unsigned char)p->src[p->pos])) p->pos++; char c = p->src[p->pos]; if (!c) { p->cur.kind = T_END; return; } if (isdigit((unsigned char)c)) { double v = 0; while (isdigit((unsigned char)p->src[p->pos])) v = v * 10 + (p->src[p->pos++] - '0'); p->cur.kind = T_NUM; p->cur.num = v; return; } p->cur.kind = T_OP; p->cur.op = c; p->pos++; }
static double expr(Parser *p);
static double factor(Parser *p) { if (p->cur.kind == T_NUM) { double v = p->cur.num; advance(p); return v; } if (p->cur.op == '-') { advance(p); return -factor(p); } advance(p); double v = expr(p); advance(p); return v; }
static double term(Parser *p) { double v = factor(p); while (p->cur.kind == T_OP && (p->cur.op == '*' || p->cur.op == '/')) { char op = p->cur.op; advance(p); double r = factor(p); v = op == '*' ? v * r : v / r; } return v; }
static double expr(Parser *p) { double v = term(p); while (p->cur.kind == T_OP && (p->cur.op == '+' || p->cur.op == '-')) { char op = p->cur.op; advance(p); double r = term(p); if (op == '+') v += r; else v -= r; } return v; }
int main(void) { const char *tests[] = { "1 + 2 * 3", "(4 - 6) * -5 / 4", "10/4 - 1" }; for (size_t i = 0; i < sizeof tests / sizeof tests[0]; i++) { Parser p = { .src = tests[i] }; advance(&p); printf("%-20s = %g\n", tests[i], expr(&p)); } return 0; }
