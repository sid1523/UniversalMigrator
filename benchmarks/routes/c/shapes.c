#include <stdio.h>

typedef enum { RECT, SQUARE } Kind;

typedef struct {
    Kind kind;
    int w, h;
} Shape;

static int area(const Shape *s) {
    switch (s->kind) {
    case RECT: return s->w * s->h;
    case SQUARE: return s->w * s->w;
    }
    return 0;
}

static const char *name(Kind kind) { return kind == RECT ? "rect" : "square"; }

int main(void) {
    Shape shapes[] = {{RECT, 3, 4}, {SQUARE, 5, 0}, {RECT, 1, 9}};
    size_t count = sizeof shapes / sizeof shapes[0];
    int largest = 0;
    for (size_t i = 0; i < count; i++) {
        int a = area(&shapes[i]);
        printf("%s %d\n", name(shapes[i].kind), a);
        if (a > largest) largest = a;
    }
    printf("largest %d\n", largest);
    return 0;
}
