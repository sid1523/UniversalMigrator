#include <stdio.h>
#include <stdlib.h>

struct node {
    int value;
    struct node *next;
};

static struct node *push(struct node *head, int value) {
    struct node *n = malloc(sizeof *n);
    if (n == NULL) exit(1);
    n->value = value;
    n->next = head;
    return n;
}

static int sum(const struct node *head) {
    int total = 0;
    for (const struct node *p = head; p != NULL; p = p->next) total += p->value;
    return total;
}

static struct node *reverse(struct node *head) {
    struct node *out = NULL;
    while (head) {
        struct node *next = head->next;
        head->next = out;
        out = head;
        head = next;
    }
    return out;
}

static void destroy(struct node *head) {
    while (head) {
        struct node *next = head->next;
        free(head);
        head = next;
    }
}

int main(void) {
    struct node *list = NULL;
    for (int i = 1; i <= 6; i++) list = push(list, i * i);
    printf("sum %d first %d\n", sum(list), list->value);
    list = reverse(list);
    for (struct node *p = list; p; p = p->next) printf("%d ", p->value);
    printf("\n");
    destroy(list);
    return 0;
}
