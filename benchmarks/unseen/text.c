#include <stdio.h>
#include <string.h>
#include <ctype.h>

static int count_words(const char *s) {
    int n = 0, in = 0;
    for (; *s; s++) {
        if (isspace((unsigned char)*s)) in = 0;
        else if (!in) { in = 1; n++; }
    }
    return n;
}

static void squeeze(char *s, char c) {
    int j = 0;
    for (int i = 0; s[i] != '\0'; i++)
        if (s[i] != c) s[j++] = s[i];
    s[j] = '\0';
}

int main(void) {
    char buf[64];
    strcpy(buf, "a man, a plan, a canal");
    printf("%d words, %zu letters\n", count_words(buf), strlen(buf));
    squeeze(buf, 'a');
    printf("[%s]\n", buf);
    int freq[26] = {0};
    for (const char *p = "hello world"; *p; p++)
        if (isalpha((unsigned char)*p)) freq[*p - 'a']++;
    for (int i = 0; i < 26; i++) if (freq[i] > 1) printf("%c=%d ", 'a' + i, freq[i]);
    printf("\n%d\n", strcmp("abc", "abd") < 0);
    return 0;
}
