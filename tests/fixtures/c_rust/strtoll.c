#include <stdio.h>
#include <stdlib.h>
#include <errno.h>
#include <inttypes.h>
int main(void) { const char *s = "  -42abc"; char *end; long long v = strtoll(s, &end, 10); printf("%lld %d [%s]\n", v, (int)(end - s), end);
 errno = 0; v = strtoll("99999999999999999999", NULL, 10); printf("%lld %d\n", v, errno == ERANGE); errno = 0; v = strtoll("-9223372036854775808", NULL, 10); printf("%lld %d\n", v, errno);
 printf("%llu %llu\n", strtoull("0x1fz", NULL, 0), strtoull("0755", NULL, 0)); printf("%" PRId64 " %" PRIu32 " %" PRIx64 "\n", (int64_t)-5, (uint32_t)7, (uint64_t)255);
 const char *none = "xyz"; char *e2; v = strtoll(none, &e2, 10); printf("%lld %d\n", v, e2 == none); printf("%llu\n", strtoull("-1", NULL, 10)); return 0; }
