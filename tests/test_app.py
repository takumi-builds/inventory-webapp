import os, sys, tempfile
from pathlib import Path

os.environ["INVENTORY_DB"] = str(Path(tempfile.mkdtemp()) / "test.db")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from app import app


def client():
    return TestClient(app)


def test_demo_data_and_low_stock():
    with client() as c:
        d = c.get("/api/items").json()
        assert len(d["items"]) == 8
        low = {i["code"] for i in d["items"] if i["low"]}
        assert low == {"A-003", "B-001", "C-001"}  # 在庫が発注点以下の3品目
        assert d["low_count"] == 3


def test_move_out_updates_stock_and_blocks_overdraw():
    with client() as c:
        item = next(i for i in c.get("/api/items").json()["items"] if i["code"] == "A-001")
        r = c.post("/api/moves", json={"item_id": item["id"], "kind": "出庫", "qty": 4, "person": "山田"})
        assert r.status_code == 201 and r.json()["stock"] == item["stock"] - 4
        r = c.post("/api/moves", json={"item_id": item["id"], "kind": "出庫", "qty": 9999})
        assert r.status_code == 400 and "在庫が足りません" in r.json()["detail"]


def test_add_item_and_duplicate_code():
    with client() as c:
        assert c.post("/api/items", json={"code": "Z-900", "name": "付箋", "min_stock": 3}).status_code == 201
        assert c.post("/api/items", json={"code": "Z-900", "name": "付箋"}).status_code == 409
        z = next(i for i in c.get("/api/items?q=付箋").json()["items"])
        assert z["stock"] == 0 and z["low"]


def test_bad_input_rejected():
    with client() as c:
        assert c.post("/api/moves", json={"item_id": 1, "kind": "出庫", "qty": 0}).status_code == 422
        assert c.post("/api/moves", json={"item_id": 1, "kind": "譲渡", "qty": 1}).status_code == 422
        assert c.post("/api/moves", json={"item_id": 9999, "kind": "入庫", "qty": 1}).status_code == 404


def test_csv_exports_have_bom_and_rows():
    with client() as c:
        r = c.get("/api/export/items.csv")
        assert r.status_code == 200 and r.content.startswith(b"\xef\xbb\xbf")
        text = r.content.decode("utf-8-sig")
        assert text.splitlines()[0].startswith("品番,品名") and "要発注" in text
        assert "初期在庫" in c.get("/api/export/moves.csv").content.decode("utf-8-sig")


def test_index_page():
    with client() as c:
        assert "備品・在庫管理" in c.get("/").text
