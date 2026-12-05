"""SQLite persistence and transactional order operations."""

import sqlite3
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path

from planning import select_lots

ROOT = Path(__file__).resolve().parent


@contextmanager
def database(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    try:
        yield db
    finally:
        db.close()


@contextmanager
def transaction(db):
    db.execute("BEGIN IMMEDIATE")
    with db:
        yield


def initialize(db, today):
    db.executescript((ROOT / "schema.sql").read_text(encoding="utf-8-sig"))
    with transaction(db):
        if db.execute("SELECT 1 FROM product LIMIT 1").fetchone():
            return
        db.executemany("INSERT INTO product VALUES (?, ?, ?, ?)", [
            ("CF-01", "Эспрессо-смесь, 1 кг", "COFFEE", 145000),
            ("CF-02", "Колумбия, 1 кг", "COFFEE", 192000),
            ("EQ-01", "Кофемолка профессиональная", "EQUIPMENT", 4800000),
            ("EQ-02", "Кофемашина двухгруппная", "EQUIPMENT", 28500000),
        ])
        db.executemany("INSERT INTO customer(name, address) VALUES (?, ?)", [
            ("Утро", "Москва, учебный адрес 1"),
            ("Зерно", "Москва, учебный адрес 2"),
        ])
        for sku, code, age, days, qty in [
            ("CF-01", "A-10", 60, 10, 4), ("CF-01", "A-28", 75, 28, 12),
            ("CF-01", "A-OLD", 90, -1, 25), ("CF-02", "B-25", 10, 25, 16),
            ("EQ-01", "G-01", 20, None, 2), ("EQ-01", "G-02", 4, None, 3),
            ("EQ-02", "M-01", 8, None, 1),
        ]:
            received = (today - timedelta(days=age)).isoformat()
            expiry = (today + timedelta(days=days)).isoformat() if days is not None else None
            db.execute(
                "INSERT INTO lot(sku,code,received,expiry,on_hand) VALUES (?,?,?,?,?)",
                (sku, code, received, expiry, qty),
            )


def receive(db, sku, code, received, expiry, qty, today):
    received_date = date.fromisoformat(received)
    expiry_date = date.fromisoformat(expiry) if expiry else None
    if not code.strip() or qty <= 0 or received_date > today:
        raise ValueError("Укажите код партии, положительное количество и дату поступления")
    with transaction(db):
        product = db.execute("SELECT kind FROM product WHERE sku = ?", (sku,)).fetchone()
        if product is None:
            raise ValueError("Выберите товар")
        if (product["kind"] == "COFFEE") != (expiry_date is not None):
            raise ValueError("Срок годности указывается для кофе")
        if expiry_date is not None and expiry_date < today:
            raise ValueError("Срок годности партии истёк")
        db.execute(
            "INSERT INTO lot(sku,code,received,expiry,on_hand) VALUES (?,?,?,?,?)",
            (sku, code.strip(), received_date.isoformat(),
             expiry_date.isoformat() if expiry_date else None, qty),
        )


def create_order(db, customer_id, lines, day):
    if not lines or any(qty <= 0 for qty in lines.values()):
        raise ValueError("Добавьте хотя бы одну позицию с положительным количеством")
    with transaction(db):
        order_id = db.execute(
            "INSERT INTO sales_order(customer_id,created,status) VALUES (?,?,'DRAFT')",
            (customer_id, day.isoformat()),
        ).lastrowid
        for sku, qty in lines.items():
            product = db.execute("SELECT price FROM product WHERE sku = ?", (sku,)).fetchone()
            if product is None:
                raise ValueError(f"Неизвестный артикул {sku}")
            db.execute("INSERT INTO order_line VALUES (?,?,?,?)",
                       (order_id, sku, qty, product["price"]))
    return order_id


def status_of(db, order_id):
    order = db.execute("SELECT status FROM sales_order WHERE id = ?", (order_id,)).fetchone()
    if order is None:
        raise ValueError("Заказ не найден")
    return order["status"]


def reserve(db, order_id, day):
    with transaction(db):
        if status_of(db, order_id) != "DRAFT":
            raise ValueError("Резервирование доступно для черновика")
        lines = db.execute("""
            SELECT l.sku, l.qty, p.kind
            FROM order_line l JOIN product p USING (sku)
            WHERE l.order_id = ? ORDER BY l.sku
        """, (order_id,))
        missing = []
        plan = []
        for sku, qty, kind in lines:
            lots = db.execute("""
                SELECT id, received, expiry, on_hand - reserved
                FROM lot WHERE sku = ? AND on_hand > reserved
            """, (sku,))
            selected, shortage = select_lots(kind, qty, lots, day.isoformat())
            if shortage:
                missing.append(f"{sku}: {shortage} ед.")
            plan.extend((order_id, sku, lot_id, units) for lot_id, units in selected)
        if missing:
            raise ValueError("Дефицит — " + ", ".join(missing))
        for order, sku, lot_id, units in plan:
            db.execute("UPDATE lot SET reserved = reserved + ? WHERE id = ?", (units, lot_id))
            db.execute("INSERT INTO allocation VALUES (?,?,?,?)", (order, sku, lot_id, units))
        db.execute("UPDATE sales_order SET status='RESERVED' WHERE id = ?", (order_id,))


def finish(db, order_id, action, day):
    if action not in {"ship", "cancel"}:
        raise ValueError("Неизвестное действие")
    with transaction(db):
        status = status_of(db, order_id)
        if status != "RESERVED" and not (status == "DRAFT" and action == "cancel"):
            raise ValueError("Действие недоступно для текущего статуса")
        if action == "ship":
            expired = db.execute("""
                SELECT lot.code FROM allocation a JOIN lot ON lot.id=a.lot_id
                WHERE a.order_id=? AND lot.expiry < ?
            """, (order_id, day.isoformat())).fetchone()
            if expired:
                raise ValueError(f"Партия {expired['code']} просрочена. Отмените заказ и создайте новый.")
        for lot_id, qty in db.execute(
            "SELECT lot_id, qty FROM allocation WHERE order_id = ?", (order_id,)
        ):
            db.execute(
                "UPDATE lot SET reserved=reserved-?, on_hand=on_hand-? WHERE id=?",
                (qty, qty if action == "ship" else 0, lot_id),
            )
        db.execute("UPDATE sales_order SET status = ? WHERE id = ?",
                   ("SHIPPED" if action == "ship" else "CANCELLED", order_id))

