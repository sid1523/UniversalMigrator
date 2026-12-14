def total(quantity: int, unit_cents: int) -> int:
    subtotal = quantity * unit_cents
    if quantity >= 10:
        return subtotal * 9 // 10
    return subtotal
