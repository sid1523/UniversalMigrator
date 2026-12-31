#include <stdio.h>
#include <stdlib.h>
typedef struct Node { int key; struct Node *left, *right; char tag[4]; } Node;
static int made;
static Node *insert(Node *t, int k) {
    if (t == NULL) { Node *n = calloc(1, sizeof(Node)); n->key = k; n->tag[0] = 'a' + k % 26; made++; return n; }
    if (k < t->key) t->left = insert(t->left, k); else if (k > t->key) t->right = insert(t->right, k);
    return t;
}
static int height(const Node *t) { if (!t) return 0; int l = height(t->left), r = height(t->right); return 1 + (l > r ? l : r); }
static void show(const Node *t, int d) { if (!t) return; show(t->left, d + 1); printf("%*s%d%s\n", d * 2, "", t->key, t->tag); show(t->right, d + 1); }
static void drop(Node *t) { if (!t) return; drop(t->left); drop(t->right); free(t); made--; }
int main(void) {
    int keys[] = {50, 30, 70, 20, 40, 60, 80, 30, 65};
    Node *root = NULL;
    for (size_t i = 0; i < sizeof keys / sizeof keys[0]; i++) root = insert(root, keys[i]);
    show(root, 0);
    printf("h=%d n=%d size=%zu\n", height(root), made, sizeof(Node));
    drop(root);
    printf("%d\n", made);
    return made;
}
