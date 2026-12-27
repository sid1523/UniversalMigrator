#include <stdio.h>

typedef struct {
    int val;
    int next;
} ListNode;

static ListNode pool[16];
static int free_idx = 0;

static int push_front(int head, int val) {
    int id = free_idx++;
    pool[id].val = val;
    pool[id].next = head;
    return id;
}

static int reverse_list(int head) {
    int prev = -1;
    int cur = head;
    while (cur >= 0) {
        int nxt = pool[cur].next;
        pool[cur].next = prev;
        prev = cur;
        cur = nxt;
    }
    return prev;
}

static int print_list(int head) {
    int sum = 0;
    int cur = head;
    while (cur >= 0) {
        printf("%d ", pool[cur].val);
        sum += pool[cur].val;
        cur = pool[cur].next;
    }
    putchar('\n');
    return sum;
}

int main(void) {
    int seeds[5] = { 10, 20, 30, 40, 50 };
    int n = (int)(sizeof seeds / sizeof seeds[0]);
    int head = -1;
    for (int i = 0; i < n; i++) {
        head = push_front(head, seeds[i]);
    }
    int s1 = print_list(head);
    head = reverse_list(head);
    int s2 = print_list(head);
    printf("n=%d s1=%d s2=%d\n", n, s1, s2);
    return 0;
}
