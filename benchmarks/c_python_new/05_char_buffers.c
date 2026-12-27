#include <ctype.h>
#include <stdio.h>
#include <string.h>

static void to_upper_buf(char *s) {
    for (int i = 0; s[i] != '\0'; i++) {
        unsigned char c = (unsigned char)s[i];
        s[i] = (char)toupper(c);
    }
}

static int count_digits(const char *s) {
    int n = 0;
    for (int i = 0; s[i] != '\0'; i++) {
        if (isdigit((unsigned char)s[i])) {
            n++;
        }
    }
    return n;
}

static void trim_trailing_spaces(char *s) {
    size_t len = strlen(s);
    while (len > 0 && isspace((unsigned char)s[len - 1])) {
        len--;
    }
    s[len] = '\0';
}

int main(void) {
    char buf[64];
    strcpy(buf, "item ");
    strcat(buf, "42b   ");
    trim_trailing_spaces(buf);
    printf("raw=[%s] len=%zu digits=%d\n", buf, strlen(buf), count_digits(buf));
    to_upper_buf(buf);
    printf("up=[%s] cmp=%d ncmp=%d\n", buf, strcmp(buf, "ITEM 42B") == 0, strncmp(buf, "ITEM 99", 5) == 0);
    return 0;
}
