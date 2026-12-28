"""在庫データの保存と集計（SQLite、標準ライブラリのみ）"""
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

DB_PATH = os.environ.get("INVENTORY_DB", str(Path(__file__).parent / "data.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  code TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL,
  category TEXT NOT NULL DEFAULT '',
  unit TEXT NOT NULL DEFAULT '個',
  min_stock INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS moves (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  item_id INTEGER NOT NULL REFERENCES items(id),
  kind TEXT NOT NULL CHECK (kind IN ('入庫','出庫')),
  qty INTEGER NOT NULL CHECK (qty > 0),
  person TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '',
  at TEXT NOT NULL
);
"""

DEMO_ITEMS = [  # 架空のデータ（小さな事務所の備品・消耗品）
    ("A-001", "コピー用紙 A4（500枚）", "事務用品", "冊", 10, 24),
    ("A-002", "ボールペン 黒", "事務用品", "本", 20, 35),
    ("A-003", "クリアファイル", "事務用品", "枚", 50, 40),
    ("B-001", "トナー（複合機用）", "消耗品", "本", 2, 1),
    ("B-002", "電池 単3（4本入）", "消耗品", "パック", 5, 8),
    ("C-001", "ハンドソープ詰替", "衛生用品", "袋", 3, 2),
    ("C-002", "マスク（50枚入）", "衛生用品", "箱", 4, 9),
    ("D-001", "USBメモリ 32GB", "PC周辺", "個", 2, 5),
]
# 架空の出庫履歴（品番, 数量, 担当, メモ, 何日前）。上の在庫数は、この出庫を引いた後の数です
DEMO_OUTS = [
    ("A-001", 6, "山田", "月次の補充", 9), ("A-002", 5, "佐藤", "新人用", 8), ("A-003", 30, "山田", "書類整理", 7),
    ("B-001", 1, "鈴木", "複合機の交換", 6), ("C-002", 1, "佐藤", "来客用", 5), ("A-001", 2, "鈴木", "", 4),
    ("B-002", 2, "山田", "リモコン用", 3), ("C-001", 1, "佐藤", "給湯室", 2), ("D-001", 1, "鈴木", "資料の受け渡し", 1),
]


@contextmanager
def connect(path=None):
    con = sqlite3.connect(path or DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    try:
        yield con
        con.commit()
    finally:
        con.close()


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def init(path=None, demo=True):
    with connect(path) as con:
        con.executescript(SCHEMA)
        if demo and con.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 0:
            base = datetime.now().replace(hour=9, minute=0, second=0, microsecond=0)
            ids = {}
            for code, name, cat, unit, mn, stock in DEMO_ITEMS:
                cur = con.execute("INSERT INTO items(code,name,category,unit,min_stock) VALUES (?,?,?,?,?)",
                                  (code, name, cat, unit, mn))
                ids[code] = cur.lastrowid
                start = stock + sum(q for c, q, *_ in DEMO_OUTS if c == code)
                con.execute("INSERT INTO moves(item_id,kind,qty,person,note,at) VALUES (?,?,?,?,?,?)",
                            (cur.lastrowid, "入庫", start, "管理者", "初期在庫",
                             (base - timedelta(days=14)).strftime("%Y-%m-%d %H:%M")))
            for code, qty, person, note, ago in DEMO_OUTS:
                con.execute("INSERT INTO moves(item_id,kind,qty,person,note,at) VALUES (?,?,?,?,?,?)",
                            (ids[code], "出庫", qty, person, note,
                             (base - timedelta(days=ago) + timedelta(hours=ago % 7)).strftime("%Y-%m-%d %H:%M")))


STOCK_SQL = """
SELECT i.*, COALESCE(SUM(CASE m.kind WHEN '入庫' THEN m.qty ELSE -m.qty END), 0) AS stock
FROM items i LEFT JOIN moves m ON m.item_id = i.id
GROUP BY i.id
"""


def list_items(con, q=""):
    rows = [dict(r) for r in con.execute(STOCK_SQL + " ORDER BY i.code")]
    if q:
        rows = [r for r in rows if q.lower() in (r["code"] + r["name"] + r["category"]).lower()]
    for r in rows:
        r["low"] = r["stock"] <= r["min_stock"]
    return rows


def stock_of(con, item_id):
    row = con.execute(STOCK_SQL.replace("GROUP BY", "WHERE i.id = ? GROUP BY"), (item_id,)).fetchone()
    return None if row is None else row["stock"]


def list_moves(con, item_id=None, limit=200):
    sql = ("SELECT m.*, i.code, i.name, i.unit FROM moves m JOIN items i ON i.id = m.item_id "
           + ("WHERE m.item_id = ? " if item_id else "") + "ORDER BY m.at DESC, m.id DESC LIMIT ?")
    args = (item_id, limit) if item_id else (limit,)
    return [dict(r) for r in con.execute(sql, args)]
