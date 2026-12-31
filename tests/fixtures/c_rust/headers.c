#include <stdio.h>
#include <float.h>
#include <strings.h>
#include <time.h>
#include <locale.h>
int main(void) { printf("%g %g %d %g\n", DBL_MAX, DBL_EPSILON, DBL_DIG, (double)FLT_MAX); printf("%d %d %d\n", strcasecmp("HeLLo", "hello"), strncasecmp("ABx", "aby", 2), strcasecmp("a", "B") < 0);
 time_t t = time(NULL); clock_t c = clock(); double el = (double)(clock() - c) / CLOCKS_PER_SEC; printf("%d %d\n", t > 1600000000, el >= 0 && el < 5); return 0; }
