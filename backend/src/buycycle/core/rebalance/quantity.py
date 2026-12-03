def shares_for_amount(amount: int, price: int) -> int:
    if amount < 0:
        raise ValueError("amount must not be negative")
    if price <= 0:
        raise ValueError("price must be positive")
    return amount // price
