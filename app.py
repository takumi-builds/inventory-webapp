"""備品・在庫管理 Webアプリ（FastAPI + SQLite）

起動: uvicorn app:app --reload  → http://127.0.0.1:8000 を開く
初回起動時に架空の品目8件を登録します（環境変数 INVENTORY_DEMO=0 で無効）。
"""
import csv
import io
import os
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

import db

STATIC = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(_app):
    db.init(demo=os.environ.get("INVENTORY_DEMO", "1") != "0")
    yield


app = FastAPI(title="備品・在庫管理", lifespan=lifespan)


class ItemIn(BaseModel):
    code: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=60)
    category: str = Field(default="", max_length=30)
    unit: str = Field(default="個", max_length=10)
    min_stock: int = Field(default=0, ge=0)


class MoveIn(BaseModel):
    item_id: int
    kind: str = Field(pattern="^(入庫|出庫)$")
    qty: int = Field(gt=0, le=100000)
    person: str = Field(default="", max_length=30)
    note: str = Field(default="", max_length=100)


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/items")
def items(q: str = ""):
    with db.connect() as con:
        rows = db.list_items(con, q)
    return {"items": rows, "low_count": sum(r["low"] for r in rows)}


@app.post("/api/items", status_code=201)
def add_item(item: ItemIn):
    with db.connect() as con:
        try:
            cur = con.execute("INSERT INTO items(code,name,category,unit,min_stock) VALUES (?,?,?,?,?)",
                              (item.code.strip(), item.name.strip(), item.category.strip(), item.unit.strip() or "個",
                               item.min_stock))
        except sqlite3.IntegrityError:
            raise HTTPException(409, f"品番 {item.code} はすでに登録されています")
        return {"id": cur.lastrowid}


@app.patch("/api/items/{item_id}")
def update_min(item_id: int, body: dict):
    mn = body.get("min_stock")
    if not isinstance(mn, int) or mn < 0:
        raise HTTPException(400, "発注点は0以上の整数で入れてください")
    with db.connect() as con:
        if con.execute("UPDATE items SET min_stock=? WHERE id=?", (mn, item_id)).rowcount == 0:
            raise HTTPException(404, "品目が見つかりません")
    return {"ok": True}


@app.post("/api/moves", status_code=201)
def add_move(m: MoveIn):
    with db.connect() as con:
        stock = db.stock_of(con, m.item_id)
        if stock is None:
            raise HTTPException(404, "品目が見つかりません")
        if m.kind == "出庫" and m.qty > stock:
            raise HTTPException(400, f"在庫が足りません（現在 {stock}）")
        con.execute("INSERT INTO moves(item_id,kind,qty,person,note,at) VALUES (?,?,?,?,?,?)",
                    (m.item_id, m.kind, m.qty, m.person.strip(), m.note.strip(), db.now()))
        return {"stock": db.stock_of(con, m.item_id)}


@app.get("/api/moves")
def moves(item_id: int | None = None):
    with db.connect() as con:
        return {"moves": db.list_moves(con, item_id)}


def _csv(name, header, rows):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows(rows)
    data = "\ufeff" + buf.getvalue()  # Excelで文字化けしないようBOMつき
    return Response(data.encode("utf-8"), media_type="text/csv",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})


@app.get("/api/export/items.csv")
def export_items():
    with db.connect() as con:
        rows = db.list_items(con)
    return _csv("在庫一覧.csv", ["品番", "品名", "分類", "単位", "在庫数", "発注点", "要発注"],
                [[r["code"], r["name"], r["category"], r["unit"], r["stock"], r["min_stock"], "要発注" if r["low"] else ""]
                 for r in rows])


@app.get("/api/export/moves.csv")
def export_moves():
    with db.connect() as con:
        rows = db.list_moves(con, limit=100000)
    return _csv("入出庫履歴.csv", ["日時", "品番", "品名", "区分", "数量", "担当", "メモ"],
                [[r["at"], r["code"], r["name"], r["kind"], r["qty"], r["person"], r["note"]] for r in rows])
