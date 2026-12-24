"""Structs of C written with braces, and local pointers to them."""
import pytest

from compiler_pipeline import oracle
from universal_migrator.uir.pipeline import migrate_source

# name: (the targets that refuse it, program)
PROGRAMS = {
    "one_struct": ((), """
#include <stdio.h>
typedef struct { const char *name; int qty; double price; } Item;
int main(void) {
    Item one = {"screw", 3, 0.5};
    printf("%s %d\\n", one.name, one.qty); return 0;
}
"""),
    "pointer_to_an_element": (("javascript", "typescript"), """
#include <stdio.h>
typedef struct { int qty; int cost; } Item;
static void raise_cost(Item *p, int by) { p->cost += by; }
int main(void) {
    Item v[2] = {{1, 10}, {2, 20}};
    Item *it = &v[1];
    it->qty = 99;
    printf("%d %d\\n", v[1].qty, it->qty);
    raise_cost(&v[0], 5);
    printf("%d\\n", v[0].cost);
    return 0;
}
"""),
    "pointer_beside_a_copy": (("python", "java", "csharp", "javascript", "typescript"), """
#include <stdio.h>
typedef struct { int qty; int cost; } Item;
int main(void) {
    Item a = {1, 10};
    const Item *p = &a;
    a.qty = 7;
    Item b = a;
    b.qty = 8;
    printf("%d %d %d\\n", p->qty, a.qty, b.qty);
    return 0;
}
"""),
    "pointer_in_a_loop": ((), """
#include <stdio.h>
typedef struct { int qty; int cost; } Item;
int main(void) {
    Item v[3] = {{1, 10}, {2, 20}, {3, 30}};
    int best = 0;
    for (int i = 0; i < 3; i++) {
        Item *it = &v[i];
        it->cost -= it->qty;
        if (it->cost > v[best].cost) best = i;
        Item *same = it;
        same->qty *= 2;
    }
    printf("%d %d %d %d\\n", best, v[0].cost, v[2].cost, v[2].qty);
    return 0;
}
"""),
    "inventory": ((), """
#include <stdio.h>
#include <stddef.h>

struct item {
    const char *name;
    int qty;
    double unit_price;
};

static const struct item inventory[] = {
    {"bolts", 120, 0.25},
    {"nuts", 300, 0.10},
    {"washers", 75, 0.05},
    {"gears", 12, 14.50},
    {"belts", 8, 22.75},
    {"motors", 3, 149.99},
};

int main(void)
{
    const size_t n = sizeof inventory / sizeof inventory[0];
    int total_qty = 0;
    double total_value = 0.0;
    double price_sum = 0.0;
    int low_stock = 0;

    printf("%-10s %5s %8s\\n", "item", "qty", "value");
    printf("%-10s %5s %8s\\n", "----------", "-----", "--------");
    for (size_t i = 0; i < n; i++) {
        const struct item *it = &inventory[i];
        double value = it->qty * it->unit_price;

        total_qty += it->qty;
        total_value += value;
        price_sum += it->unit_price;
        if (it->qty < 10) {
            low_stock++;
        }
        printf("%-10s %5d %.2f\\n", it->name, it->qty, value);
    }
    printf("%-10s %5s %8s\\n", "----------", "-----", "--------");
    printf("%-10s %5d %.2f\\n", "total", total_qty, total_value);
    printf("low stock items: %d\\n", low_stock);
    printf("average unit price: %.2f\\n", price_sum / (double)n);
    return 0;
}
"""),
}
MOVED = """
#include <stdio.h>
typedef struct { int qty; int cost; } Item;
int main(void) {
    Item v[3] = {{1, 10}, {2, 20}, {3, 30}};
    int best = 0;
    for (int i = 0; i < 3; i++) {
        Item *it = &v[i];
        it->cost -= it->qty;
        if (it->cost > v[best].cost) best = i;
        Item *same = it;
        i += 0;
    }
    printf("%d %d %d %d\\n", best, v[0].cost, v[2].cost, v[2].qty);
    return 0;
}
"""


@pytest.mark.parametrize("target", [t for t in oracle.ALL_LANGS if t != "c"])
@pytest.mark.parametrize("name", PROGRAMS)
def test_prints_the_same_or_is_refused(name, target):
    refusing, source = PROGRAMS[name]
    if target in refusing:
        with pytest.raises(ValueError):
            migrate_source(source, "c", target, use_cache=False)
        return
    ready = oracle.available_toolchains()
    if not (ready["c"] and ready[target]):
        pytest.skip(f"cannot run c or {target} here")
    want = oracle.observe_program(source, "c")
    assert want[0] == 0 and want[1]
    assert oracle.observe_program(migrate_source(source, "c", target, use_cache=False), target)[:2] == want[:2]


@pytest.mark.parametrize("target", [t for t in oracle.ALL_LANGS if t != "c"])
def test_a_pointer_that_moves_is_refused(target):
    with pytest.raises(ValueError, match="does not always point to the same struct"):
        migrate_source(MOVED, "c", target, use_cache=False)
