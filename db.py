"""SQLite storage."""
import os
import sqlite3

import pandas as pd

DB_PATH = os.environ.get("RECEIPT_DB", "receipts.db")

SCHEMA_TEXT = """Table receipts(id INTEGER, store TEXT, date TEXT 'YYYY-MM-DD', total REAL,
  currency TEXT, category TEXT, image_name TEXT, invoice_no TEXT)
Table items(id INTEGER, receipt_id INTEGER -> receipts.id, name TEXT, quantity REAL, price REAL)
category values: Food, Transport, Household, Shopping, Entertainment, Medical, Other"""


def _conn():
    return sqlite3.connect(DB_PATH)


def init():
    with _conn() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS receipts(
          id INTEGER PRIMARY KEY AUTOINCREMENT, store TEXT, date TEXT, total REAL,
          currency TEXT, category TEXT, image_name TEXT, invoice_no TEXT);
        CREATE TABLE IF NOT EXISTS items(
          id INTEGER PRIMARY KEY AUTOINCREMENT, receipt_id INTEGER, name TEXT,
          quantity REAL, price REAL,
          FOREIGN KEY(receipt_id) REFERENCES receipts(id));
        """)
        cols = [r[1] for r in c.execute("PRAGMA table_info(receipts)")]
        if "invoice_no" not in cols:  # migrate databases created by the older version
            c.execute("ALTER TABLE receipts ADD COLUMN invoice_no TEXT")


def invoice_exists(invoice_no: str) -> bool:
    if not invoice_no:
        return False
    with _conn() as c:
        row = c.execute("SELECT 1 FROM receipts WHERE invoice_no=? LIMIT 1",
                        (invoice_no.strip().upper(),)).fetchone()
    return row is not None


def insert_receipt(r: dict, image_name: str = "") -> int:
    with _conn() as c:
        cur = c.execute(
            "INSERT INTO receipts(store,date,total,currency,category,image_name,invoice_no) "
            "VALUES(?,?,?,?,?,?,?)",
            (r["store"], r["date"], r["total"], r["currency"], r["category"], image_name,
             (r.get("invoice_no") or "").strip().upper()))
        rid = cur.lastrowid
        c.executemany(
            "INSERT INTO items(receipt_id,name,quantity,price) VALUES(?,?,?,?)",
            [(rid, i["name"], i["quantity"], i["price"]) for i in r.get("items", [])])
        return rid


def delete_receipt(receipt_id: int):
    with _conn() as c:
        c.execute("DELETE FROM items WHERE receipt_id=?", (receipt_id,))
        c.execute("DELETE FROM receipts WHERE id=?", (receipt_id,))


def query_df(sql: str, readonly: bool = False, params=None) -> pd.DataFrame:
    if readonly:  # used for LLM-generated SQL: cannot modify data
        conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    else:
        conn = _conn()
    try:
        return pd.read_sql_query(sql, conn, params=params)
    finally:
        conn.close()


def seed_if_empty(csv_path: str = "data/demo_receipts.csv", categories=None) -> int:
    """Fill the database with demo records (and their QR-decoded items) when it has no
    user data yet, so the dashboard and questions work on first launch."""
    import json
    if not os.path.exists(csv_path):
        return 0
    df = pd.read_csv(csv_path, dtype=str).fillna("")
    demo = set(df["image_name"])
    with _conn() as c:
        names = {r[0] for r in c.execute("SELECT image_name FROM receipts")}
        n_items = c.execute("SELECT COUNT(*) FROM items").fetchone()[0]
        cats = {r[0] for r in c.execute("SELECT DISTINCT category FROM receipts")}
        outdated = not n_items or (categories and not cats <= set(categories))
        if names and (not names <= demo or not outdated):
            return 0  # user data present, or the current demo data is already loaded
        c.execute("DELETE FROM items")
        c.execute("DELETE FROM receipts")
    for _, r in df.iterrows():
        items = json.loads(r["items"]) if r.get("items") else []
        insert_receipt({"store": r["store"], "date": r["date"], "total": float(r["total"] or 0),
                        "currency": r["currency"], "category": r["category"],
                        "invoice_no": r["invoice_no"], "items": items}, r["image_name"])
    return len(df)
