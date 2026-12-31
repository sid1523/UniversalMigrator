#include <stdio.h>

enum status { OK, INVALID, INSUFFICIENT };

typedef struct {
    const char *owner;
    int balance;
    int entries;
} Account;

static enum status deposit(Account *a, int amount) {
    if (amount <= 0) return INVALID;
    a->balance += amount;
    a->entries++;
    return OK;
}

static enum status withdraw(Account *a, int amount) {
    if (amount > a->balance) return INSUFFICIENT;
    a->balance -= amount;
    a->entries++;
    return OK;
}

int main(void) {
    Account ann = {"Ann", 50, 0};
    deposit(&ann, 25);
    withdraw(&ann, 60);
    if (withdraw(&ann, 100) == INSUFFICIENT) printf("refused: %s needs %d more\n", ann.owner, 100 - ann.balance);
    if (deposit(&ann, -1) == INVALID) printf("invalid: amount must be positive\n");
    printf("%s %d %d\n", ann.owner, ann.balance, ann.entries);
    return 0;
}
