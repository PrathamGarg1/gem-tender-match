import sqlite3
from pathlib import Path

from app.db.database import Database
from app.db.products import product_counts


def test_product_totals_ignore_unrelated_expired_and_closed_bids(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.sqlite")
    with sqlite3.connect(":memory:") as conn:
        conn.execute("CREATE TABLE tenders(title TEXT, is_open INTEGER, end_at TEXT)")
        conn.executemany(
            "INSERT INTO tenders VALUES (?, ?, ?)",
            [
                ("All In One Personal Computers", 1, None),
                ("advanced desktops", 1, "2999-12-30"),
                ("advanced desktops", 1, "2000-01-01"),
                ("advanced desktops", 0, None),
                ("A different product", 1, None),
            ],
        )
        counts = product_counts(db, conn, 1)
        assert counts["Desktops"] == 2 and sum(counts.values()) == 2
        conn.execute("UPDATE tenders SET is_open=0")
        assert product_counts(db, conn, 2)["Desktops"] == 0
