"""Local desktop prototype for cafe distribution."""

import argparse
import sqlite3
import tkinter as tk
from datetime import date
from pathlib import Path
from tkinter import messagebox, ttk

from store import create_order, database, finish, initialize, receive, reserve

STATUSES = dict(DRAFT="Черновик", RESERVED="В резерве",
                SHIPPED="Отгружен", CANCELLED="Отменён")


def grid_table(parent, columns, height):
    table = ttk.Treeview(parent, columns=tuple(columns), show="headings", height=height)
    for name, width in columns.items():
        table.heading(name, text=name)
        table.column(name, width=width, minwidth=40)
    scroll = ttk.Scrollbar(parent, orient="vertical", command=table.yview)
    table.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right", fill="y")
    table.pack(fill="both", expand=True)
    return table


def load_rows(table, rows):
    table.delete(*table.get_children())
    for row in rows:
        table.insert("", "end", values=tuple(row))


def money(kopecks):
    return f"{kopecks // 100:,}".replace(",", " ") + f",{kopecks % 100:02d} ₽"


class DistributionApp:
    def __init__(self, root, db):
        self.root, self.db = root, db
        self.cart = {}
        root.title("Дистрибуция кофе и оборудования")
        root.geometry("1140x760")
        root.minsize(1000, 670)
        style = ttk.Style(root)
        style.theme_use("clam")
        root.configure(background="#F7EFE7")
        style.configure("TFrame", background="#F7EFE7")
        style.configure("TLabel", background="#F7EFE7", foreground="#412E26")
        style.configure("TNotebook", background="#F7EFE7")
        style.configure("Treeview", background="#FFFBF7", fieldbackground="#FFFBF7",
                        foreground="#412E26")
        style.configure("Treeview.Heading", background="#EBD6C4", foreground="#412E26")
        style.map("Treeview", background=[("selected", "#8A5E49")])
        style.configure("Treeview", rowheight=27, font=("Segoe UI", 10))
        style.configure("Treeview.Heading", font=("Segoe UI", 10, "bold"))
        style.configure("TButton", padding=(9, 5))
        style.configure("TNotebook.Tab", padding=(18, 8))
        style.configure("Accent.TButton", background="#8A5E49", foreground="white")
        style.map("Accent.TButton", background=[("active", "#704938")])
        head = tk.Frame(root, bg="#543A2D", padx=24, pady=14)
        head.pack(fill="x")
        tk.Label(head, text="Поставки для кофеен", font=("Segoe UI", 22, "bold"),
                 bg="#543A2D", fg="white").pack(anchor="w")
        tk.Label(head, text="Заявки и складские партии", font=("Segoe UI", 11),
                 bg="#543A2D", fg="#F3DCC9").pack(anchor="w")
        notebook = ttk.Notebook(root)
        notebook.pack(fill="both", expand=True, padx=19, pady=14)
        self.orders_page = ttk.Frame(notebook, padding=12)
        self.stock_page = ttk.Frame(notebook, padding=12)
        notebook.add(self.orders_page, text="Заказы")
        notebook.add(self.stock_page, text="Склад")
        self.products = {f"{sku} — {name}": sku for sku, name in db.execute(
            "SELECT sku,name FROM product ORDER BY sku")}
        self.customers = {f"{name} · {address}": ident for ident, name, address in db.execute(
            "SELECT id,name,address FROM customer ORDER BY name")}
        self.feedback = tk.StringVar(value="Выберите товары для нового заказа.")
        ttk.Label(root, textvariable=self.feedback, padding=(22, 0, 0, 10)).pack(fill="x")
        self.build_orders()
        self.build_stock()
        self.refresh()

    def combo(self, parent, values, width):
        widget = ttk.Combobox(parent, values=list(values), width=width, state="readonly")
        widget.current(0)
        widget.pack(side="left", padx=(0, 8))
        return widget

    def button(self, bar, label, action, accent=False):
        ttk.Button(bar, text=label, command=lambda: self.perform(action),
                   style="Accent.TButton" if accent else "TButton").pack(side="left", padx=(0, 6))

    def perform(self, action):
        try:
            self.feedback.set(action() or "Готово.")
            self.refresh()
        except (ValueError, sqlite3.Error, OverflowError) as error:
            messagebox.showwarning("Операция не выполнена", str(error), parent=self.root)

    def build_orders(self):
        page = self.orders_page
        ttk.Label(page, text="Новый заказ", font=("Segoe UI", 13, "bold")).pack(anchor="w")
        bar = ttk.Frame(page, padding=(0, 7))
        bar.pack(fill="x")
        self.cafe = self.combo(bar, self.customers, 34)
        self.product = self.combo(bar, self.products, 34)
        self.quantity = ttk.Entry(bar, width=6)
        self.quantity.insert(0, "1")
        self.quantity.pack(side="left", padx=(0, 7))
        self.button(bar, "Добавить позицию", self.add_item)
        frame = ttk.Frame(page)
        frame.pack(fill="x")
        self.cart_table = grid_table(frame, {"Артикул": 120, "Товар": 350, "Количество": 125}, 3)
        bar = ttk.Frame(page, padding=(0, 7))
        bar.pack(fill="x")
        self.button(bar, "Создать заказ", self.save_order, True)
        self.button(bar, "Удалить позицию", self.remove_item)
        orders = ttk.Frame(page)
        orders.pack(fill="both", expand=True)
        self.order_table = grid_table(
            orders, {"№": 55, "Кофейня": 180, "Дата": 120, "Статус": 140, "Сумма": 140}, 5
        )
        self.order_table.bind("<<TreeviewSelect>>", lambda _: self.refresh_details())
        bar = ttk.Frame(page, padding=(0, 7))
        bar.pack(fill="x")
        self.button(bar, "Зарезервировать", self.reserve_selected, True)
        self.button(bar, "Отгрузить", lambda: self.finish_selected("ship"))
        self.button(bar, "Отменить заказ", lambda: self.finish_selected("cancel"))
        detail = ttk.Frame(page)
        detail.pack(fill="x")
        self.details = grid_table(detail, {"Артикул": 100, "Товар": 300,
                                           "Заказано": 100, "Партия": 130, "Подобрано": 120}, 3)

    def build_stock(self):
        page = self.stock_page
        ttk.Label(page, text="Принять партию", font=("Segoe UI", 13, "bold")).pack(anchor="w")
        form = ttk.Frame(page, padding=(0, 8))
        form.pack(fill="x")
        self.stock_product = self.combo(form, self.products, 29)
        self.receipt_inputs = []
        for label, value, width in [
            ("Партия", "", 11), ("Приход (ГГГГ-ММ-ДД)", date.today().isoformat(), 12),
            ("Годен до (для кофе)", "", 12), ("Количество", "1", 6),
        ]:
            field = ttk.Frame(form, padding=(0, 0, 10, 0))
            field.pack(side="left")
            ttk.Label(field, text=label).pack(anchor="w")
            entry = ttk.Entry(field, width=width)
            entry.insert(0, value)
            entry.pack(anchor="w")
            self.receipt_inputs.append(entry)
        self.button(form, "Принять", self.save_lot, True)
        frame = ttk.Frame(page)
        frame.pack(fill="both", expand=True)
        self.stock_table = grid_table(frame, {
            "Артикул": 80, "Товар": 235, "Партия": 90, "Поступила": 100,
            "Годен до": 100, "На складе": 85, "Резерв": 70, "Доступно": 85, "Состояние": 115,
        }, 12)

    def add_item(self):
        sku = self.products[self.product.get()]
        qty = int(self.quantity.get())
        if qty <= 0:
            raise ValueError("Количество должно быть положительным")
        self.cart[sku] = self.cart.get(sku, 0) + qty
        return f"Добавлена позиция {sku}."

    def remove_item(self):
        row = self.selected(self.cart_table, "Выберите позицию")
        del self.cart[row[0]]

    def save_order(self):
        ident = create_order(self.db, self.customers[self.cafe.get()], self.cart, date.today())
        self.cart.clear()
        return f"Создан заказ № {ident}. Выберите его в списке для резервирования."

    def save_lot(self):
        code, received, expiry, qty = (entry.get().strip() for entry in self.receipt_inputs)
        receive(self.db, self.products[self.stock_product.get()], code, received, expiry,
                int(qty), date.today())
        for field in (self.receipt_inputs[0], self.receipt_inputs[2]):
            field.delete(0, "end")
        return f"Партия {code} принята."

    def selected(self, table, error="Выберите заказ"):
        selected = table.selection()
        if not selected:
            raise ValueError(error)
        return table.item(selected[0], "values")

    def reserve_selected(self):
        ident = int(self.selected(self.order_table)[0])
        reserve(self.db, ident, date.today())
        return f"Заказ № {ident} зарезервирован."

    def finish_selected(self, action):
        ident = int(self.selected(self.order_table)[0])
        finish(self.db, ident, action, date.today())
        verb = "отгружен" if action == "ship" else "отменён"
        return f"Заказ № {ident} {verb}."

    def refresh_details(self):
        selection = self.order_table.selection()
        rows = []
        if selection:
            order_id = self.order_table.item(selection[0], "values")[0]
            rows = self.db.execute("""
                SELECT l.sku,p.name,l.qty,COALESCE(b.code,'—'),COALESCE(a.qty,'—')
                FROM order_line l JOIN product p USING (sku)
                LEFT JOIN allocation a USING (order_id,sku)
                LEFT JOIN lot b ON b.id=a.lot_id
                WHERE l.order_id=? ORDER BY l.sku,a.lot_id
            """, (order_id,))
        load_rows(self.details, rows)

    def refresh(self):
        day = date.today().isoformat()
        present = {sku: name for sku, name in self.db.execute("SELECT sku,name FROM product")}
        load_rows(self.cart_table, ((sku, present[sku], qty) for sku, qty in self.cart.items()))
        current = self.order_table.selection()
        active_id = self.order_table.item(current[0], "values")[0] if current else None
        self.order_table.delete(*self.order_table.get_children())
        for ident, name, created, status, total in self.db.execute("""
            SELECT o.id,c.name,o.created,o.status,SUM(l.qty*l.price)
            FROM sales_order o JOIN customer c ON c.id=o.customer_id
            JOIN order_line l ON l.order_id=o.id GROUP BY o.id ORDER BY o.id DESC
        """):
            item = self.order_table.insert("", "end", values=(
                ident, name, created, STATUSES[status], money(total)))
            if str(ident) == active_id:
                self.order_table.selection_set(item)
        self.refresh_details()
        rows = self.db.execute("""
            SELECT l.sku,p.name,l.code,l.received,COALESCE(l.expiry,'—'),
                   l.on_hand,l.reserved,
                   CASE WHEN l.expiry < :day OR l.received > :day
                        THEN 0 ELSE l.on_hand-l.reserved END,
                   CASE WHEN l.expiry < :day THEN 'Просрочена'
                        WHEN l.received > :day THEN 'Ожидается' ELSE 'Принята' END
            FROM lot l JOIN product p USING(sku)
            ORDER BY l.sku,l.expiry,l.received,l.id
        """, {"day": day})
        load_rows(self.stock_table, rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path(__file__).with_name("distribution.db"))
    args = parser.parse_args()
    with database(args.db) as db:
        initialize(db, date.today())
        root = tk.Tk()
        DistributionApp(root, db)
        root.mainloop()


if __name__ == "__main__":
    main()

