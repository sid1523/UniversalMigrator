#include <stdio.h>

enum op { PUSH, ADD, MUL, DUP, SWAP, JNZ, DEC, HALT };

struct vm {
    int stack[32];
    int sp;
    int pc;
    long long steps;
};

static void vm_push(struct vm *m, int v) { m->stack[m->sp++] = v; }
static int vm_pop(struct vm *m) { return m->stack[--m->sp]; }

static int run(struct vm *m, const int *code) {
    for (;;) {
        m->steps++;
        switch (code[m->pc++]) {
        case PUSH: vm_push(m, code[m->pc++]); break;
        case ADD: { int b = vm_pop(m), a = vm_pop(m); vm_push(m, a + b); break; }
        case MUL: { int b = vm_pop(m), a = vm_pop(m); vm_push(m, a * b); break; }
        case DUP: vm_push(m, m->stack[m->sp - 1]); break;
        case SWAP: {
            int t = m->stack[m->sp - 1];
            m->stack[m->sp - 1] = m->stack[m->sp - 2];
            m->stack[m->sp - 2] = t;
            break;
        }
        case DEC: m->stack[m->sp - 1]--; break;
        case JNZ: {
            int to = code[m->pc++];
            if (m->stack[m->sp - 1]) m->pc = to;
            break;
        }
        case HALT: return m->stack[m->sp - 2];
        default: return -1;
        }
    }
}

int main(void) {
    /* acc n: acc *= 2; n-- until zero */
    const int code[] = {PUSH, 1, PUSH, 10, SWAP, PUSH, 2, MUL, SWAP, DEC, JNZ, 4, HALT};
    struct vm m = {{0}, 0, 0, 0};
    int result = run(&m, code);
    printf("%d after %lld steps, sp %d\n", result, m.steps, m.sp);
    return 0;
}
