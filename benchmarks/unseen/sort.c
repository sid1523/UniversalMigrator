#include <stdio.h>
#include <stdlib.h>
#define N 9

typedef struct { int left, right, key; } Node;
static Node pool[32];
static int used = 0;

static int insert(int root, int key) {
    if (root < 0) { pool[used].left = pool[used].right = -1; pool[used].key = key; return used++; }
    if (key < pool[root].key) pool[root].left = insert(pool[root].left, key);
    else pool[root].right = insert(pool[root].right, key);
    return root;
}
static void walk(int root, int depth) {
    if (root < 0) return;
    walk(pool[root].left, depth + 1);
    printf("%*s%d\n", depth * 2, "", pool[root].key);
    walk(pool[root].right, depth + 1);
}
static void sort(int *a, int n) {
    for (int gap = n / 2; gap > 0; gap /= 2)
        for (int i = gap; i < n; i++) {
            int v = a[i], j = i;
            while (j >= gap && a[j - gap] > v) { a[j] = a[j - gap]; j -= gap; }
            a[j] = v;
        }
}
int main(void) {
    int a[N] = {5, 3, 8, 1, 9, 2, 7, 3, 0};
    int root = -1;
    for (int i = 0; i < N; i++) root = insert(root, a[i]);
    walk(root, 0);
    sort(a, N);
    for (int i = 0; i < N; i++) printf("%d%c", a[i], i + 1 < N ? ' ' : '\n');
    return 0;
}
