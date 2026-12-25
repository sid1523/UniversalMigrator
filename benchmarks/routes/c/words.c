#include <ctype.h>
#include <stdio.h>
#include <string.h>

#define MAX_WORDS 32

struct entry {
    char word[32];
    int count;
};

static int find(const struct entry *entries, int n, const char *word) {
    for (int i = 0; i < n; i++) {
        if (strcmp(entries[i].word, word) == 0) return i;
    }
    return -1;
}

int main(void) {
    const char *text = "The quick fox. The lazy dog! A quick, quick end.";
    struct entry entries[MAX_WORDS];
    int n = 0, total = 0, len = 0;
    char word[32];
    for (const char *p = text;; p++) {
        if (isalpha((unsigned char)*p)) {
            word[len++] = (char)tolower((unsigned char)*p);
        } else if (len > 0) {
            word[len] = '\0';
            len = 0;
            int at = find(entries, n, word);
            if (at < 0) {
                strcpy(entries[n].word, word);
                entries[n].count = 1;
                n++;
            } else {
                entries[at].count++;
            }
            total++;
        }
        if (*p == '\0') break;
    }
    for (int i = 0; i < n; i++) printf("%s: %d\n", entries[i].word, entries[i].count);
    printf("total %d\n", total);
    return 0;
}
