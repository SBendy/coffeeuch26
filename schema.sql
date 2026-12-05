CREATE TABLE IF NOT EXISTS product (
    sku TEXT PRIMARY KEY NOT NULL,
    name TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('COFFEE', 'EQUIPMENT')),
    price INTEGER NOT NULL CHECK (price > 0)
) STRICT;

CREATE TABLE IF NOT EXISTS customer (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    address TEXT NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS lot (
    id INTEGER PRIMARY KEY,
    sku TEXT NOT NULL REFERENCES product(sku),
    code TEXT NOT NULL,
    received TEXT NOT NULL,
    expiry TEXT CHECK (expiry IS NULL OR expiry >= received),
    on_hand INTEGER NOT NULL CHECK (on_hand >= 0),
    reserved INTEGER NOT NULL DEFAULT 0 CHECK (reserved BETWEEN 0 AND on_hand),
    UNIQUE (sku, code),
    UNIQUE (id, sku)
) STRICT;

CREATE TABLE IF NOT EXISTS sales_order (
    id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES customer(id),
    created TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('DRAFT', 'RESERVED', 'SHIPPED', 'CANCELLED'))
) STRICT;

CREATE TABLE IF NOT EXISTS order_line (
    order_id INTEGER NOT NULL REFERENCES sales_order(id),
    sku TEXT NOT NULL REFERENCES product(sku),
    qty INTEGER NOT NULL CHECK (qty > 0),
    price INTEGER NOT NULL CHECK (price > 0),
    PRIMARY KEY (order_id, sku)
) STRICT;

CREATE TABLE IF NOT EXISTS allocation (
    order_id INTEGER NOT NULL,
    sku TEXT NOT NULL,
    lot_id INTEGER NOT NULL,
    qty INTEGER NOT NULL CHECK (qty > 0),
    PRIMARY KEY (order_id, sku, lot_id),
    FOREIGN KEY (order_id, sku) REFERENCES order_line(order_id, sku),
    FOREIGN KEY (lot_id, sku) REFERENCES lot(id, sku)
) STRICT;

CREATE INDEX IF NOT EXISTS ix_lot_selection ON lot(sku, expiry, received, id);
CREATE INDEX IF NOT EXISTS ix_order_customer ON sales_order(customer_id);
CREATE INDEX IF NOT EXISTS ix_allocation_lot ON allocation(lot_id, sku);

