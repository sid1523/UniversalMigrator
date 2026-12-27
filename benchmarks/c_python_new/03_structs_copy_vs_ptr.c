#include <stdio.h>

typedef struct {
    int x;
    int y;
} Vec2;

typedef struct {
    Vec2 pos;
    Vec2 vel;
    int id;
} Body;

static Vec2 add_copy(Vec2 a, Vec2 b) {
    a.x += b.x;
    a.y += b.y;
    return a;
}

static void step_body(Body *b, int dt) {
    b->pos.x += b->vel.x * dt;
    b->pos.y += b->vel.y * dt;
}

static void swap_vec(Vec2 *a, Vec2 *b) {
    Vec2 tmp = *a;
    *a = *b;
    *b = tmp;
}

int main(void) {
    Vec2 p = {3, -4};
    Vec2 q = {10, 20};
    Vec2 r = add_copy(p, q);
    Vec2 copy = p;
    copy.x = 999;
    printf("p=%d,%d r=%d,%d copy=%d,%d\n", p.x, p.y, r.x, r.y, copy.x, copy.y);
    Body body = {{1, 2}, {3, -1}, 7};
    step_body(&body, 4);
    printf("body=%d:%d,%d\n", body.id, body.pos.x, body.pos.y);
    swap_vec(&p, &q);
    printf("swapped p=%d,%d q=%d,%d\n", p.x, p.y, q.x, q.y);
    return 0;
}
