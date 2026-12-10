"""Data layer: loads the synthetic workbook into SQLite and exposes typed lookups.

All business logic reads data through DataStore, so swapping SQLite for a real
DMS / OMS API later only touches this file.
"""
from __future__ import annotations

import datetime as dt
import os
import sqlite3
from pathlib import Path

import openpyxl

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_XLSX = ROOT / "data" / "Marico_Synthetic_Data.xlsx"
DEFAULT_DB = ROOT / "data" / "marico.db"

# Stock snapshot date in the workbook. "Days_Since_Last_Order" is measured from it,
# so the prototype treats it as "today" for consistent logic.
SNAPSHOT_DATE = dt.date(2026, 11, 20)

SHEETS = {
    "Retailer_Master": "retailers",
    "Product_Master": "products",
    "Purchase_History": "purchase_history",
    "Distributor_Inventory": "inventory",
    "Retailer_Preferences": "preferences",
    "Call_Scenarios": "call_scenarios",
}


def _clean(v):
    if isinstance(v, str):
        return v.strip()
    if isinstance(v, (dt.datetime, dt.date)):
        return v.strftime("%Y-%m-%d")
    return v


def build_db(xlsx_path: Path = DEFAULT_XLSX, db_path: Path = DEFAULT_DB) -> Path:
    """(Re)build the SQLite database from the workbook. Blank rows are dropped."""
    db_path = Path(db_path)
    if db_path.exists():
        db_path.unlink()
    wb = openpyxl.load_workbook(xlsx_path, data_only=True, read_only=True)
    con = sqlite3.connect(db_path)
    for sheet, table in SHEETS.items():
        rows = list(wb[sheet].iter_rows(values_only=True))
        header = [str(h).strip() for h in rows[0] if h is not None]
        data = [
            tuple(_clean(v) for v in r[: len(header)])
            for r in rows[1:]
            if r and any(v not in (None, "") for v in r[: len(header)])
        ]
        cols = ", ".join(f'"{h}"' for h in header)
        con.execute(f'CREATE TABLE "{table}" ({cols})')
        con.executemany(
            f'INSERT INTO "{table}" VALUES ({", ".join("?" * len(header))})', data
        )
    con.commit()
    con.close()
    return db_path


class DataStore:
    """In-memory view of the SQLite data with write-through for stock reservations."""

    def __init__(self, db_path: Path | str = DEFAULT_DB, xlsx_path: Path | str = DEFAULT_XLSX):
        self.db_path = Path(db_path)
        if not self.db_path.exists():
            build_db(Path(xlsx_path), self.db_path)
        self.con = sqlite3.connect(self.db_path, check_same_thread=False)
        self.con.row_factory = sqlite3.Row
        self.reload()

    def _all(self, table):
        return [dict(r) for r in self.con.execute(f'SELECT * FROM "{table}"')]

    def reload(self):
        self.retailers = {r["Retailer_ID"]: r for r in self._all("retailers")}
        self.products = {p["SKU_ID"]: p for p in self._all("products")}
        self.preferences = {p["Retailer_ID"]: p for p in self._all("preferences")}
        self.inventory = {(i["Distributor_ID"], i["SKU_ID"]): i for i in self._all("inventory")}
        self.history: dict[str, list[dict]] = {}
        for h in self._all("purchase_history"):
            self.history.setdefault(h["Retailer_ID"], []).append(h)
        self.scenarios = self._all("call_scenarios")
        self.by_contact = {r["Synthetic_Contact_ID"]: r for r in self.retailers.values()}

    # ---- lookups -------------------------------------------------------------
    def retailer(self, rid: str) -> dict | None:
        return self.retailers.get(rid)

    def identify(self, key: str) -> dict | None:
        """Identify a retailer by Retailer_ID or synthetic contact ID (caller ID)."""
        key = (key or "").strip().upper()
        return self.retailers.get(key) or self.by_contact.get(key)

    def prefs(self, rid: str) -> dict:
        return self.preferences.get(rid, {})

    def product(self, sku: str) -> dict | None:
        return self.products.get(sku)

    def retailer_history(self, rid: str) -> list[dict]:
        return self.history.get(rid, [])

    def history_for(self, rid: str, sku: str) -> dict | None:
        return next((h for h in self.retailer_history(rid) if h["SKU_ID"] == sku), None)

    def stock(self, distributor_id: str, sku: str) -> dict:
        inv = self.inventory.get((distributor_id, sku))
        if not inv:
            return {"available": 0, "status": "Not stocked", "last_updated": None}
        return {
            "available": int(inv["Available_Stock_Units"]),
            "status": inv["Stock_Status"],
            "last_updated": inv["Last_Updated"],
        }

    def reserve_stock(self, distributor_id: str, sku: str, qty: int):
        """Decrement stock once an order is confirmed, so later calls see the new level."""
        inv = self.inventory[(distributor_id, sku)]
        new = int(inv["Available_Stock_Units"]) - int(qty)
        if new < 0:
            raise ValueError("Reservation exceeds stock")
        status = "Out of stock" if new == 0 else ("Low stock" if new <= 15 else "Available")
        inv["Available_Stock_Units"], inv["Stock_Status"] = new, status
        self.con.execute(
            'UPDATE inventory SET "Available_Stock_Units"=?, "Stock_Status"=? '
            'WHERE "Distributor_ID"=? AND "SKU_ID"=?',
            (new, status, distributor_id, sku),
        )
        self.con.commit()


def fresh_store(tmp_dir: str | Path) -> DataStore:
    """A brand-new store in a temp folder (used by tests so runs never interfere)."""
    tmp_dir = Path(tmp_dir)
    tmp_dir.mkdir(parents=True, exist_ok=True)
    db = tmp_dir / "marico_test.db"
    build_db(DEFAULT_XLSX, db)
    return DataStore(db)


if __name__ == "__main__":
    p = build_db()
    s = DataStore(p)
    print(f"Built {p}: {len(s.retailers)} retailers, {len(s.products)} SKUs, "
          f"{sum(len(v) for v in s.history.values())} history rows, {len(s.inventory)} inventory rows")
    os.sys.exit(0)
