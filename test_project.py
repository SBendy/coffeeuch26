import os
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

from planning import select_lots
from store import create_order, database, finish, initialize, receive, reserve, status_of

DAY = date(2026, 12, 5)
ROOT = Path(__file__).resolve().parent
CASES = (
    ("COFFEE", 8, [(1, "2026-10-06", "2026-12-15", 4),
                   (2, "2026-09-21", "2027-01-02", 12),
                   (3, "2026-09-06", "2026-12-04", 25)], ([(1, 4), (2, 4)], 0)),
    ("EQUIPMENT", 3, [(2, "2026-12-01", None, 3), (1, "2026-11-15", None, 2)],
     ([(1, 2), (2, 1)], 0)),
    ("COFFEE", 7, [(2, "2026-11-01", "2026-12-05", 2),
                   (1, "2026-11-01", "2026-12-05", 1),
                   (3, "2026-11-01", "2026-12-07", 0),
                   (4, "2026-12-06", "2026-12-07", 9)], ([(1, 1), (2, 2)], 4)),
    ("COFFEE", 1, [], ([], 1)),
)


class PlanningTests(unittest.TestCase):
    def test_python_expected_results(self):
        for kind, qty, lots, expected in CASES:
            with self.subTest(kind=kind, qty=qty):
                self.assertEqual(select_lots(kind, qty, lots, DAY.isoformat()), expected)

    def test_invalid_quantity(self):
        with self.assertRaises(ValueError):
            select_lots("COFFEE", 0, [], DAY.isoformat())

    def test_compiled_java_matches_expected_and_python(self):
        home = os.environ.get("JAVA_HOME")
        javac = str(Path(home) / "bin" / "javac") if home else shutil.which("javac")
        java = str(Path(home) / "bin" / "java") if home else shutil.which("java")
        if not javac or not java:
            self.skipTest("JDK 17+ required for cross-language tests")
        with tempfile.TemporaryDirectory() as output:
            subprocess.run([javac, "--release", "17", "-d", output,
                            str(ROOT / "java" / "Planner.java")], check=True)
            for kind, qty, lots, expected in CASES:
                with self.subTest(kind=kind, qty=qty):
                    payload = "".join(
                        f"{i}\t{received}\t{expiry or ''}\t{free}\n"
                        for i, received, expiry, free in lots
                    )
                    run = subprocess.run(
                        [java, "-cp", output, "Planner", kind, str(qty), DAY.isoformat()],
                        input=payload, encoding="utf-8", capture_output=True, check=True,
                    )
                    rows = [line.split("\t") for line in run.stdout.splitlines()]
                    result = ([(int(i), int(q)) for i, q in rows[:-1]], int(rows[-1][1]))
                    self.assertEqual(rows[-1][0], "SHORTAGE")
                    self.assertEqual(result, expected)
                    self.assertEqual(result, select_lots(kind, qty, lots, DAY.isoformat()))


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "test.db"
        context = database(self.path)
        self.db = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        initialize(self.db, DAY)

    def order(self, **lines):
        return create_order(self.db, 1, lines, DAY)

    def lot(self, code):
        return tuple(self.db.execute(
            "SELECT on_hand,reserved FROM lot WHERE code=?", (code,)
        ).fetchone())

    def test_mixed_order_reserve_and_ship(self):
        ident = self.order(**{"CF-01": 8, "EQ-01": 3})
        reserve(self.db, ident, DAY)
        self.assertEqual(self.lot("A-10"), (4, 4))
        self.assertEqual(self.lot("A-28"), (12, 4))
        self.assertEqual(self.lot("A-OLD"), (25, 0))
        self.assertEqual(self.lot("G-01"), (2, 2))
        self.assertEqual(self.lot("G-02"), (3, 1))
        finish(self.db, ident, "ship", DAY)
        self.assertEqual(status_of(self.db, ident), "SHIPPED")
        self.assertEqual(self.lot("A-28"), (8, 0))
        self.assertEqual(self.lot("G-02"), (2, 0))
        with self.assertRaises(ValueError):
            finish(self.db, ident, "ship", DAY)

    def test_shortage_keeps_all_lines_unreserved(self):
        ident = self.order(**{"CF-01": 4, "EQ-02": 2})
        with self.assertRaisesRegex(ValueError, "EQ-02: 1"):
            reserve(self.db, ident, DAY)
        self.assertEqual(self.lot("A-10"), (4, 0))
        self.assertEqual(status_of(self.db, ident), "DRAFT")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM allocation").fetchone()[0], 0)

    def test_expired_after_reservation_and_cancel(self):
        ident = self.order(**{"CF-01": 2})
        reserve(self.db, ident, DAY)
        with self.assertRaisesRegex(ValueError, "просрочена"):
            finish(self.db, ident, "ship", DAY + timedelta(days=11))
        self.assertEqual(status_of(self.db, ident), "RESERVED")
        self.assertEqual(self.lot("A-10"), (4, 2))
        finish(self.db, ident, "cancel", DAY + timedelta(days=11))
        self.assertEqual(self.lot("A-10"), (4, 0))
        self.assertEqual(status_of(self.db, ident), "CANCELLED")

    def test_receipt_rule_and_duplicate_key(self):
        with self.assertRaises(ValueError):
            receive(self.db, "CF-01", "NEW", DAY.isoformat(), "", 4, DAY)
        receive(self.db, "EQ-01", "NEW", DAY.isoformat(), "", 4, DAY)
        with self.assertRaises(sqlite3.IntegrityError):
            receive(self.db, "EQ-01", "NEW", DAY.isoformat(), "", 4, DAY)
        self.assertEqual(self.lot("NEW"), (4, 0))

    def test_two_connections_compete_for_last_unit(self):
        orders = [self.order(**{"EQ-02": 1}) for _ in range(2)]

        def attempt(ident):
            with database(self.path) as conn:
                try:
                    reserve(conn, ident, DAY)
                    return True
                except ValueError:
                    return False

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sum(pool.map(attempt, orders)), 1)
        self.assertEqual(self.lot("M-01"), (1, 1))

    def test_sql_rejects_mismatched_batch_sku(self):
        ident = self.order(**{"CF-01": 1})
        lot_id = self.db.execute("SELECT id FROM lot WHERE sku='CF-02'").fetchone()[0]
        with self.assertRaises(sqlite3.IntegrityError):
            with self.db:
                self.db.execute("INSERT INTO allocation VALUES (?,?,?,?)",
                                (ident, "CF-01", lot_id, 1))


if __name__ == "__main__":
    unittest.main()

