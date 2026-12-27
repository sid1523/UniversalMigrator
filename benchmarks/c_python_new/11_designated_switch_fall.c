#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>

typedef struct {
    int x;
    int y;
    bool active;
} Point;

typedef struct {
    Point start;
    Point end;
    int tag;
} Segment;

static int classify_fallthrough(int code) {
    int score = 0;
    switch (code) {
    case 1:
        score += 100;
        /* intentional fallthrough */
    case 2:
        score += 20;
        /* intentional fallthrough */
    case 3:
        score += 3;
        break;
    case 4:
        score = 40;
        break;
    default:
        score = -1;
        break;
    }
    return score;
}

int main(void) {
    Point p = { .y = 9, .active = true, .x = -3 };
    Segment seg = { .end = { .x = 12, .y = 4 }, .tag = 7, .start = p };
    printf("seg=%d (%d,%d,%d)->(%d,%d,%d)\n",
           seg.tag, seg.start.x, seg.start.y, (int)seg.start.active,
           seg.end.x, seg.end.y, (int)seg.end.active);
    int total = 0;
    for (int i = 0; i <= 5; i++) {
        int s = classify_fallthrough(i);
        printf("%d:%d ", i, s);
        total += s;
    }
    printf("total=%d\n", total);
    return 0;
}
