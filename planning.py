"""Procedural implementation of the stock selection algorithm."""


def select_lots(kind, quantity, lots, day):
    """Return pairs of (lot ID, quantity) and outstanding demand.

    Each candidate is (ID, receipt date, expiry date or None, free units).
    Dates use YYYY-MM-DD. Lot IDs are unique within the input.
    """
    if quantity <= 0 or kind not in {"COFFEE", "EQUIPMENT"}:
        raise ValueError("Некорректный вид товара или количество")
    eligible = [
        lot for lot in lots
        if lot[3] > 0 and lot[1] <= day
        and ((kind == "COFFEE" and lot[2] is not None and lot[2] >= day)
             or (kind == "EQUIPMENT" and lot[2] is None))
    ]
    if kind == "COFFEE":
        eligible.sort(key=lambda lot: (lot[2], lot[1], lot[0]))
    else:
        eligible.sort(key=lambda lot: (lot[1], lot[0]))
    selected = []
    remaining = quantity
    for lot_id, _, _, free in eligible:
        take = min(remaining, free)
        selected.append((lot_id, take))
        remaining -= take
        if remaining == 0:
            break
    return selected, remaining

