#include <stdio.h>
#include <stdint.h>
#include <math.h>
#include <string.h>
#define N 3
enum op { ADD, MUL = 5, NEG }; typedef double (*fn)(double, double);
static double add(double a, double b) { return a + b; } static double mul(double a, double b) { return a * b; }
typedef struct { double m[N][N]; } Mat; typedef struct { int x, y; Mat *p; } Ref;
static Mat times(const Mat *a, const Mat *b) { Mat r; memset(&r, 0, sizeof r); for (int i = 0; i < N; i++) for (int j = 0; j < N; j++) for (int k = 0; k < N; k++) r.m[i][j] += a->m[i][k] * b->m[k][j]; return r; }
static uint32_t crc(const uint8_t *d, size_t n) { uint32_t c = ~0u; while (n--) { c ^= *d++; for (int k = 0; k < 8; k++) c = c & 1 ? (c >> 1) ^ 0xEDB88320u : c >> 1; } return ~c; }
int main(void) { Mat a = {{{1, 2, 3}, {4, 5, 6}, {7, 8, 9}}}, id = {{{1}, {0, 1}, {0, 0, 1}}}; Mat r = times(&a, &a); Mat q = times(&r, &id); for (int i = 0; i < N; i++) { for (int j = 0; j < N; j++) printf("%6.1f%c", q.m[i][j], j == N - 1 ? '\n' : ' '); }
  fn f[2] = {add, mul}; for (int i = 0; i < 2; i++) printf("%g ", f[i](3, 4)); puts(""); Ref z = {.y = 2, .p = &a}; z.p->m[0][0] = 42; printf("%g %d %d\n", a.m[0][0], z.x, NEG);
  const char *s = "123456789"; printf("%08x %zu\n", crc((const uint8_t *)s, strlen(s)), sizeof(Ref) > 8 ? (size_t)1 : 0); int i = 0; do { switch (i % 4) { case 0: printf("a"); case 1: printf("b"); break; case 2: continue; default: printf("d"); } } while (++i < 6); printf("\n%.3f %.3f %d\n", sqrt(2), pow(2, 0.5), (int)floor(-2.5)); goto end; puts("no"); end: return 0; }
