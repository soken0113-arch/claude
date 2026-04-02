import sqlite3
import os
from datetime import datetime, date
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify, make_response

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-key-change-in-production")
DB_PATH = os.path.join(os.path.dirname(__file__), "invoice.db")

PLATING_TYPES = ["ニッケル", "クローム", "亜鉛", "無電解", "アルマイト"]


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    conn = get_db()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS customers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            address TEXT,
            phone TEXT,
            created_at TEXT DEFAULT (datetime('now','localtime'))
        );

        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_number TEXT NOT NULL UNIQUE,
            customer_id INTEGER NOT NULL,
            order_date TEXT NOT NULL,
            delivery_date TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT '受注',
            notes TEXT,
            created_at TEXT DEFAULT (datetime('now','localtime')),
            FOREIGN KEY (customer_id) REFERENCES customers(id)
        );

        CREATE TABLE IF NOT EXISTS order_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL,
            item_name TEXT NOT NULL,
            plating_type TEXT NOT NULL,
            quantity INTEGER NOT NULL,
            unit_price INTEGER NOT NULL,
            FOREIGN KEY (order_id) REFERENCES orders(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS deliveries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            delivery_number TEXT NOT NULL UNIQUE,
            order_id INTEGER NOT NULL,
            delivery_date TEXT NOT NULL,
            notes TEXT,
            created_at TEXT DEFAULT (datetime('now','localtime')),
            FOREIGN KEY (order_id) REFERENCES orders(id)
        );

        CREATE TABLE IF NOT EXISTS invoices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            invoice_number TEXT NOT NULL UNIQUE,
            customer_id INTEGER NOT NULL,
            issue_date TEXT NOT NULL,
            due_date TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT '未入金',
            notes TEXT,
            created_at TEXT DEFAULT (datetime('now','localtime')),
            FOREIGN KEY (customer_id) REFERENCES customers(id)
        );

        CREATE TABLE IF NOT EXISTS invoice_orders (
            invoice_id INTEGER NOT NULL,
            order_id INTEGER NOT NULL,
            PRIMARY KEY (invoice_id, order_id),
            FOREIGN KEY (invoice_id) REFERENCES invoices(id) ON DELETE CASCADE,
            FOREIGN KEY (order_id) REFERENCES orders(id)
        );
    """)
    conn.commit()
    conn.close()


def generate_number(prefix, table, column):
    conn = get_db()
    today = date.today().strftime("%Y%m%d")
    pattern = f"{prefix}-{today}-%"
    row = conn.execute(
        f"SELECT {column} FROM {table} WHERE {column} LIKE ? ORDER BY {column} DESC LIMIT 1",
        (pattern,),
    ).fetchone()
    conn.close()
    if row:
        last_seq = int(row[0].split("-")[-1])
        seq = last_seq + 1
    else:
        seq = 1
    return f"{prefix}-{today}-{seq:03d}"


# --- Dashboard ---
@app.route("/")
def index():
    conn = get_db()
    order_count = conn.execute("SELECT COUNT(*) FROM orders WHERE status='受注'").fetchone()[0]
    delivery_count = conn.execute("SELECT COUNT(*) FROM deliveries").fetchone()[0]
    invoice_unpaid = conn.execute("SELECT COUNT(*) FROM invoices WHERE status='未入金'").fetchone()[0]
    customer_count = conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0]
    recent_orders = conn.execute("""
        SELECT o.*, c.name as customer_name
        FROM orders o JOIN customers c ON o.customer_id = c.id
        ORDER BY o.created_at DESC LIMIT 5
    """).fetchall()
    conn.close()
    return render_template(
        "index.html",
        order_count=order_count,
        delivery_count=delivery_count,
        invoice_unpaid=invoice_unpaid,
        customer_count=customer_count,
        recent_orders=recent_orders,
    )


# --- Customers ---
@app.route("/customers")
def customers():
    conn = get_db()
    rows = conn.execute("SELECT * FROM customers ORDER BY created_at DESC").fetchall()
    conn.close()
    return render_template("customers.html", customers=rows)


@app.route("/customers/add", methods=["POST"])
def customer_add():
    name = request.form["name"].strip()
    address = request.form.get("address", "").strip()
    phone = request.form.get("phone", "").strip()
    if not name:
        flash("顧客名を入力してください", "error")
        return redirect(url_for("customers"))
    conn = get_db()
    conn.execute("INSERT INTO customers (name, address, phone) VALUES (?,?,?)", (name, address, phone))
    conn.commit()
    conn.close()
    flash("顧客を登録しました", "success")
    return redirect(url_for("customers"))


@app.route("/customers/<int:cid>/delete", methods=["POST"])
def customer_delete(cid):
    conn = get_db()
    conn.execute("DELETE FROM customers WHERE id=?", (cid,))
    conn.commit()
    conn.close()
    flash("顧客を削除しました", "success")
    return redirect(url_for("customers"))


# --- Orders (受注伝票) ---
@app.route("/orders")
def orders():
    conn = get_db()
    rows = conn.execute("""
        SELECT o.*, c.name as customer_name,
               (SELECT SUM(oi.quantity * oi.unit_price) FROM order_items oi WHERE oi.order_id = o.id) as total
        FROM orders o JOIN customers c ON o.customer_id = c.id
        ORDER BY o.created_at DESC
    """).fetchall()
    customers = conn.execute("SELECT id, name FROM customers ORDER BY name").fetchall()
    conn.close()
    return render_template("orders.html", orders=rows, customers=customers, plating_types=PLATING_TYPES)


@app.route("/orders/add", methods=["POST"])
def order_add():
    customer_id = request.form["customer_id"]
    order_date = request.form["order_date"]
    delivery_date = request.form["delivery_date"]
    notes = request.form.get("notes", "").strip()

    item_names = request.form.getlist("item_name[]")
    plating_types = request.form.getlist("plating_type[]")
    quantities = request.form.getlist("quantity[]")
    unit_prices = request.form.getlist("unit_price[]")

    if not customer_id or not order_date or not delivery_date:
        flash("必須項目を入力してください", "error")
        return redirect(url_for("orders"))

    order_number = generate_number("ORD", "orders", "order_number")
    conn = get_db()
    cur = conn.execute(
        "INSERT INTO orders (order_number, customer_id, order_date, delivery_date, notes) VALUES (?,?,?,?,?)",
        (order_number, customer_id, order_date, delivery_date, notes),
    )
    order_id = cur.lastrowid

    for i in range(len(item_names)):
        if item_names[i].strip():
            conn.execute(
                "INSERT INTO order_items (order_id, item_name, plating_type, quantity, unit_price) VALUES (?,?,?,?,?)",
                (order_id, item_names[i].strip(), plating_types[i], int(quantities[i]), int(unit_prices[i])),
            )
    conn.commit()
    conn.close()
    flash(f"受注伝票 {order_number} を作成しました", "success")
    return redirect(url_for("orders"))


@app.route("/orders/<int:oid>")
def order_detail(oid):
    conn = get_db()
    order = conn.execute("""
        SELECT o.*, c.name as customer_name, c.address as customer_address, c.phone as customer_phone
        FROM orders o JOIN customers c ON o.customer_id = c.id WHERE o.id=?
    """, (oid,)).fetchone()
    items = conn.execute("SELECT * FROM order_items WHERE order_id=?", (oid,)).fetchall()
    conn.close()
    if not order:
        flash("受注伝票が見つかりません", "error")
        return redirect(url_for("orders"))
    return render_template("order_detail.html", order=order, items=items)


@app.route("/orders/<int:oid>/status", methods=["POST"])
def order_status(oid):
    status = request.form["status"]
    conn = get_db()
    conn.execute("UPDATE orders SET status=? WHERE id=?", (status, oid))
    conn.commit()
    conn.close()
    flash("ステータスを更新しました", "success")
    return redirect(url_for("order_detail", oid=oid))


# --- Deliveries (納品書) ---
@app.route("/deliveries")
def deliveries():
    conn = get_db()
    rows = conn.execute("""
        SELECT d.*, o.order_number, c.name as customer_name
        FROM deliveries d
        JOIN orders o ON d.order_id = o.id
        JOIN customers c ON o.customer_id = c.id
        ORDER BY d.created_at DESC
    """).fetchall()
    available_orders = conn.execute("""
        SELECT o.id, o.order_number, c.name as customer_name
        FROM orders o JOIN customers c ON o.customer_id = c.id
        WHERE o.status = '受注'
        ORDER BY o.order_date DESC
    """).fetchall()
    conn.close()
    return render_template("deliveries.html", deliveries=rows, available_orders=available_orders)


@app.route("/deliveries/add", methods=["POST"])
def delivery_add():
    order_id = request.form["order_id"]
    delivery_date = request.form["delivery_date"]
    notes = request.form.get("notes", "").strip()

    delivery_number = generate_number("DLV", "deliveries", "delivery_number")
    conn = get_db()
    conn.execute(
        "INSERT INTO deliveries (delivery_number, order_id, delivery_date, notes) VALUES (?,?,?,?)",
        (delivery_number, order_id, delivery_date, notes),
    )
    conn.execute("UPDATE orders SET status='納品済' WHERE id=?", (order_id,))
    conn.commit()
    conn.close()
    flash(f"納品書 {delivery_number} を作成しました", "success")
    return redirect(url_for("deliveries"))


@app.route("/deliveries/<int:did>")
def delivery_detail(did):
    conn = get_db()
    delivery = conn.execute("""
        SELECT d.*, o.order_number, o.order_date,
               c.name as customer_name, c.address as customer_address, c.phone as customer_phone
        FROM deliveries d
        JOIN orders o ON d.order_id = o.id
        JOIN customers c ON o.customer_id = c.id
        WHERE d.id=?
    """, (did,)).fetchone()
    items = conn.execute("SELECT * FROM order_items WHERE order_id=?", (delivery["order_id"],)).fetchall()
    conn.close()
    if not delivery:
        flash("納品書が見つかりません", "error")
        return redirect(url_for("deliveries"))
    return render_template("delivery_detail.html", delivery=delivery, items=items)


# --- Invoices (請求書) ---
@app.route("/invoices")
def invoices():
    conn = get_db()
    rows = conn.execute("""
        SELECT i.*, c.name as customer_name,
               (SELECT SUM(oi.quantity * oi.unit_price)
                FROM invoice_orders io
                JOIN order_items oi ON oi.order_id = io.order_id
                WHERE io.invoice_id = i.id) as total
        FROM invoices i JOIN customers c ON i.customer_id = c.id
        ORDER BY i.created_at DESC
    """).fetchall()
    customers = conn.execute("SELECT id, name FROM customers ORDER BY name").fetchall()
    conn.close()
    return render_template("invoices.html", invoices=rows, customers=customers)


@app.route("/api/customer_orders/<int:cid>")
def api_customer_orders(cid):
    conn = get_db()
    rows = conn.execute("""
        SELECT o.id, o.order_number, o.order_date,
               (SELECT SUM(oi.quantity * oi.unit_price) FROM order_items oi WHERE oi.order_id = o.id) as total
        FROM orders o WHERE o.customer_id=? AND o.status='納品済'
        AND o.id NOT IN (SELECT order_id FROM invoice_orders)
        ORDER BY o.order_date DESC
    """, (cid,)).fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])


@app.route("/invoices/add", methods=["POST"])
def invoice_add():
    customer_id = request.form["customer_id"]
    issue_date = request.form["issue_date"]
    due_date = request.form["due_date"]
    notes = request.form.get("notes", "").strip()
    order_ids = request.form.getlist("order_ids[]")

    if not customer_id or not issue_date or not due_date or not order_ids:
        flash("必須項目を入力してください", "error")
        return redirect(url_for("invoices"))

    invoice_number = generate_number("INV", "invoices", "invoice_number")
    conn = get_db()
    cur = conn.execute(
        "INSERT INTO invoices (invoice_number, customer_id, issue_date, due_date, notes) VALUES (?,?,?,?,?)",
        (invoice_number, customer_id, issue_date, due_date, notes),
    )
    invoice_id = cur.lastrowid
    for oid in order_ids:
        conn.execute("INSERT INTO invoice_orders (invoice_id, order_id) VALUES (?,?)", (invoice_id, int(oid)))
        conn.execute("UPDATE orders SET status='請求済' WHERE id=?", (int(oid),))
    conn.commit()
    conn.close()
    flash(f"請求書 {invoice_number} を作成しました", "success")
    return redirect(url_for("invoices"))


@app.route("/invoices/<int:iid>")
def invoice_detail(iid):
    conn = get_db()
    invoice = conn.execute("""
        SELECT i.*, c.name as customer_name, c.address as customer_address, c.phone as customer_phone
        FROM invoices i JOIN customers c ON i.customer_id = c.id WHERE i.id=?
    """, (iid,)).fetchone()
    order_rows = conn.execute("""
        SELECT o.* FROM orders o
        JOIN invoice_orders io ON io.order_id = o.id
        WHERE io.invoice_id=?
    """, (iid,)).fetchall()
    all_items = []
    for o in order_rows:
        items = conn.execute("SELECT * FROM order_items WHERE order_id=?", (o["id"],)).fetchall()
        all_items.extend(items)
    conn.close()
    if not invoice:
        flash("請求書が見つかりません", "error")
        return redirect(url_for("invoices"))
    return render_template("invoice_detail.html", invoice=invoice, orders=order_rows, items=all_items)


@app.route("/invoices/<int:iid>/status", methods=["POST"])
def invoice_status(iid):
    status = request.form["status"]
    conn = get_db()
    conn.execute("UPDATE invoices SET status=? WHERE id=?", (status, iid))
    conn.commit()
    conn.close()
    flash("ステータスを更新しました", "success")
    return redirect(url_for("invoice_detail", iid=iid))


if __name__ == "__main__":
    init_db()
    app.run(debug=True, host="0.0.0.0", port=5000)
