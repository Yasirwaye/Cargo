"""With 10,000 shipments (years of a busy branch) every screen stays fast. The limits are generous (slow laptops) and come from tools/perf.py."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import unittest

from tools import perf


class Performance(unittest.TestCase):
    def test_everything_staff_do_all_day_is_fast_with_10000_shipments(self):
        results = perf.measure(10000)
        slow = [(label, round(took, 2), limit) for label, took, limit in results if took > limit]
        self.assertEqual(slow, [], "too slow with 10,000 shipments")

    def test_the_balances_list_finds_every_unpaid_shipment_not_just_the_newest_few_thousand(self):
        import uuid
        from database.queries import shipments
        db, users, _ = perf.build(5200)
        with db.get_db(write=True) as conn:                              # the OLDEST shipment is unpaid and owed
            oldest = conn.execute("SELECT id FROM shipments ORDER BY created_at LIMIT 1").fetchone()[0]
            conn.execute("DELETE FROM payments WHERE shipment_id = ?", (oldest,))
            conn.execute("UPDATE shipments SET derived_status = 'DELIVERED' WHERE id = ?", (oldest,))
        ids = [s["id"] for s in shipments.outstanding(db)["shipments"]]
        self.assertIn(oldest, ids)
        self.assertGreater(len(ids), 1500)


if __name__ == "__main__":
    unittest.main()
