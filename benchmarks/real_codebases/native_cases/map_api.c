#include "map.h"

#include <assert.h>
#include <stdio.h>

int main(void) {
    map_int_t map;
    char key[32];
    map_init(&map);
    assert(map_get_(&map.base, "absent") == NULL);

    for (int index = 0; index < 128; ++index) {
        snprintf(key, sizeof key, "key-%d", index);
        assert(map_set(&map, key, index - 31) == 0);
    }
    assert(map_set(&map, "empty-value", 0) == 0);
    assert(map_set(&map, "", -99) == 0);
    assert(*(int *)map_get_(&map.base, "") == -99);
    assert(*(int *)map_get_(&map.base, "empty-value") == 0);
    assert(map_set(&map, "key-31", 500) == 0);
    assert(*(int *)map_get_(&map.base, "key-31") == 500);

    for (int index = 0; index < 128; index += 2) {
        snprintf(key, sizeof key, "key-%d", index);
        map_remove(&map, key);
        assert(map_get_(&map.base, key) == NULL);
    }
    unsigned count = 0;
    int sum = 0;
    map_iter_t iter = map_iter(&map);
    const char *name;
    while ((name = map_next(&map, &iter)) != NULL) {
        int *value = (int *)map_get_(&map.base, name);
        assert(value != NULL);
        sum += *value;
        ++count;
    }
    assert(count == 66);
    printf("%u entries, sum %d\n", count, sum);
    map_deinit(&map);
    return 0;
}
