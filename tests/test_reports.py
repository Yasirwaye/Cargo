"""The six reports are checked against the raw records, currency by currency, and against the spreadsheet files they write."""
import csv
import tempfile
import unittest
from pathlib import Path

from database.queries import customers, dayclose, manifests, operations, payments, rates, reports, shipments
from database.queries.permissions import NotAllowed
from sync import numbers
from tests.test_domain import PACKAGE, RECIPIENT, YEAR, local_db

TODAY = rates.business_date()


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.db, self.ids = local_db()
        with self.db.get_db(write=True) as conn:
            numbers.add_block(conn, "manifest", YEAR, 1, 50)
        self.c, self.m, self.w, self.a, self.o = (self.ids[r] for r in ("counter", "manager", "warehouse", "accountant", "owner"))
        rates.set_rate(self.db, self.m, "130")
        cid = customers.create_customer(self.db, self.c, "Ali Mohamed", "0700 111 222")
        make = lambda cur, charge, carrier="DHL", country="Somalia", packages=1: shipments.create_shipment(  # noqa: E731
            self.db, self.c, cid, {**RECIPIENT, "country": country}, [PACKAGE] * packages, [{"kind": "freight", "amount_minor": charge}, {"kind": "discount", "amount_minor": -1000}], cur,
            year=YEAR, carrier=carrier, tracking_no="T")["id"]
        self.kes1, self.kes2 = make("KES", 100000, packages=2), make("KES", 50000, "Aramex", "Uganda")
        self.usd1 = make("USD", 20000, "DHL", "Kenya")
        payments.record_payment(self.db, self.c, self.kes1, 120000, "KES", "cash", year=YEAR, give_change_in="KES")       # 1,200 paid for 990 -> 210 change
        payments.record_payment(self.db, self.c, self.kes2, 20000, "KES", "mpesa", year=YEAR)
        self.usd_payment = payments.record_payment(self.db, self.c, self.usd1, 5000, "USD", "cash", year=YEAR)
        payments.record_payment(self.db, self.c, self.kes2, 200, "USD", "cash", year=YEAR, usd_in_kes="130")              # USD 2 on a KES shipment
        payments.reverse_payment(self.db, self.m, self.usd_payment["id"], "wrong shipment")
        payments.record_swap(self.db, self.m, "USD", 10000, "KES", 1300000)
        for step in ("RECEIVED", "PACKED"):
            shipments.add_event(self.db, self.w, self.kes1, step)
        shipments.add_event(self.db, self.w, self.kes2, "RECEIVED")
        shipments.add_event(self.db, self.w, self.kes2, "ON_HOLD", "waiting")
        dayclose.close_day(self.db, self.c, TODAY, {"KES": {"counted_minor": 100, "note": "short"}})

    def raw(self, sql, *args):
        with self.db.get_db() as conn:
            return conn.execute(sql, args).fetchall()

    def cell(self, report, row_label, col_name, **match):
        index = [n for n, _ in report.columns].index(col_name)
        for row in report.rows:
            if row[0] == row_label and all(row[[n for n, _ in report.columns].index(k)] == v for k, v in match.items()):
                return row[index]
        self.fail(f"no row {row_label} {match} in {[r[:3] for r in report.rows]}")

    def test_daily_summary_matches_the_raw_records(self):
        r = reports.daily_summary(self.db, TODAY)
        self.assertEqual(self.cell(r, "Shipments registered", "Count"), 3)
        self.assertEqual(self.cell(r, "Packages registered", "Count"), 4)
        self.assertEqual(self.cell(r, "Put on hold", "Count"), 1)
        self.assertEqual(self.cell(r, "Billed (charges added)", "Amount", Currency="KES"), (100000 - 1000) + (50000 - 1000))
        self.assertEqual(self.cell(r, "Billed (charges added)", "Amount", Currency="USD"), 20000 - 1000)
        self.assertEqual(self.cell(r, "Payments received: Cash", "Amount", Currency="KES"), 120000)
        self.assertEqual(self.cell(r, "Payments received: M-Pesa", "Amount", Currency="KES"), 20000)
        self.assertEqual(self.cell(r, "Payments received: Cash", "Amount", Currency="USD"), 5000 + 200)
        self.assertEqual(self.cell(r, "Payments reversed: Cash", "Amount", Currency="USD"), 5000)
        self.assertEqual(self.cell(r, "Change given back", "Amount", Currency="KES"), 120000 - 99000)
        self.assertEqual(self.cell(r, "Currency swap: received USD", "Amount", Currency="USD"), 10000)
        self.assertEqual(self.cell(r, "Currency swap: paid out KES", "Amount", Currency="KES"), 1300000)
        self.assertEqual(self.cell(reports.daily_summary(self.db, "2020-01-01"), "Shipments registered", "Count"), 0)

    def test_breakdown_groups_add_up_to_the_total_and_billed_stays_per_currency(self):
        for group, expected_groups in (("status", {"PACKED", "ON_HOLD", "CREATED"}), ("carrier", {"DHL", "Aramex"}), ("destination", {"Somalia", "Uganda", "Kenya"})):
            r = reports.shipments_breakdown(self.db, TODAY, TODAY, group)
            names = {row[0] for row in r.rows if row[0] != "TOTAL"}
            self.assertEqual(names, expected_groups, group)
            total = r.rows[-1]
            self.assertEqual(total[0], "TOTAL")
            self.assertEqual(total[1], 3)
            self.assertEqual(total[2], 4)
            self.assertEqual(total[3], 4 * PACKAGE["weight_g"])
            self.assertEqual((total[4], total[5]), ((100000 - 1000) + (50000 - 1000), 20000 - 1000), "KES and USD are separate columns")
            self.assertEqual(sum(row[1] for row in r.rows[:-1]), total[1])
        with self.assertRaises(ValueError):
            reports.shipments_breakdown(self.db, TODAY, TODAY, "colour")

    def test_revenue_and_cash_per_currency(self):
        r = reports.revenue_and_cash(self.db, TODAY, TODAY)
        money = lambda section, item, cur: self.cell(r, section, "Amount", Item=item, Currency=cur)  # noqa: E731
        self.assertEqual(money("Billed", "NET BILLED", "KES"), 99000 + 49000)
        self.assertEqual(money("Billed", "NET BILLED", "USD"), 19000)
        self.assertEqual(money("Billed", "Freight", "KES"), 150000)
        self.assertEqual(money("Billed", "Discount", "KES"), -2000)
        self.assertEqual(money("Money received", "Cash", "KES"), 120000)
        self.assertEqual(money("Money received", "Cash", "USD"), 5200)
        self.assertEqual(money("Money reversed", "Cash", "USD"), 5000)
        self.assertEqual(money("Money kept", "NET RECEIVED (received - reversed - change)", "KES"), 120000 + 20000 - 21000)
        self.assertEqual(money("Money kept", "NET RECEIVED (received - reversed - change)", "USD"), 5200 - 5000)
        currencies = {row[2] for row in r.rows}
        self.assertTrue(currencies <= {"KES", "USD"})

    def test_outstanding_balances_are_per_currency_and_equal_the_sum_of_the_shipments(self):
        r = reports.outstanding(self.db)
        shipment_rows = [row for row in r.rows if not row[0].startswith("TOTAL")]
        for cur in ("KES", "USD"):
            total = next(row for row in r.rows if row[0] == f"TOTAL {cur}")
            self.assertEqual(total[8], sum(row[8] for row in shipment_rows if row[5] == cur))
            self.assertEqual(total[6] - total[7], total[8])
        raw = shipments.outstanding(self.db)["by_currency"]
        self.assertEqual({cur: next(row for row in r.rows if row[0] == f"TOTAL {cur}")[8] for cur in raw}, {cur: v["owed_minor"] for cur, v in raw.items()})
        self.assertNotIn(self.kes1, [row[0] for row in shipment_rows], "a fully paid shipment is not listed")

    def test_cash_reconciliation_shows_the_closed_and_the_unclosed(self):
        r = reports.cash_reconciliation(self.db, TODAY, TODAY)
        by_currency = {row[1]: row for row in r.rows}
        kes, usd = by_currency["KES"], by_currency["USD"]
        self.assertEqual((kes[2], kes[3], kes[4], kes[5]), (dayclose.expected(self.db, TODAY)["KES"]["expected"], 100, 100 - dayclose.expected(self.db, TODAY)["KES"]["expected"], "Pending"))
        self.assertEqual((usd[3], usd[5]), (None, "NOT CLOSED"))
        self.assertEqual(usd[2], dayclose.expected(self.db, TODAY)["USD"]["expected"])
        with self.assertRaises(ValueError):
            reports.cash_reconciliation(self.db, "2020-01-01", TODAY)

    def test_staff_activity_counts_match_and_only_managers_see_it(self):
        r = reports.run(self.db, self.m, "staff_activity", start=TODAY, end=TODAY)
        by_name = {row[0]: row for row in r.rows}
        counter = by_name["Counter"]
        self.assertEqual(counter[2], 3)                      # shipments registered
        self.assertEqual(counter[3], 4)                      # payments taken
        warehouse = by_name["Warehouse"]
        self.assertEqual(warehouse[5], 4)                    # three steps and a hold
        self.assertEqual(by_name["Manager"][4], 1)           # the reversal
        self.assertEqual((counter[8], counter[9]), (120000 + 20000, 5000 + 200))   # received, per currency
        with self.assertRaises(NotAllowed):
            reports.run(self.db, self.a, "staff_activity")
        with self.assertRaises(NotAllowed):
            reports.run(self.db, self.c, "daily_summary")
        with self.assertRaises(NotAllowed):
            reports.run(self.db, self.w, "outstanding")

    def test_who_may_open_what(self):
        self.assertEqual(set(reports.allowed("owner")), set(reports.REPORTS))
        self.assertEqual(set(reports.allowed("accountant")), set(reports.REPORTS) - {"staff_activity"})
        self.assertEqual(reports.allowed("counter"), [])
        self.assertEqual(reports.allowed("warehouse"), [])

    def test_csv_files_hold_exactly_what_is_on_screen_in_plain_numbers(self):
        folder = Path(tempfile.mkdtemp())
        for key, params in (("daily_summary", {}), ("shipments_breakdown", {"group_by": "carrier"}), ("revenue_and_cash", {}), ("outstanding", {}), ("cash_reconciliation", {}), ("staff_activity", {})):
            report = reports.run(self.db, self.o, key, **params)
            path = folder / f"{key}.csv"
            self.assertEqual(reports.to_csv(report, path), len(report.rows))
            with open(path, newline="", encoding="utf-8-sig") as file:
                read = list(csv.reader(file))
            self.assertEqual(read[0], [n for n, _ in report.columns])
            self.assertEqual(len(read) - 1, len(report.rows))
            for row, line in zip(report.rows, read[1:]):
                self.assertEqual(line, [report.plain(row, i) for i in range(len(report.columns))])
            self.assertFalse(any("," in cell and cell.replace(",", "").replace(".", "").isdigit() for line in read[1:] for cell in line), "no thousands separators in a spreadsheet file")
        outstanding = reports.run(self.db, self.o, "outstanding")
        with open(folder / "outstanding.csv", newline="", encoding="utf-8-sig") as file:
            rows = list(csv.DictReader(file))
        total = next(r for r in rows if r["Reference"] == "TOTAL KES")
        self.assertEqual(round(float(total["Owed"]) * 100), next(r for r in outstanding.rows if r[0] == "TOTAL KES")[8])

    def test_bad_days_are_refused(self):
        with self.assertRaises(ValueError):
            reports.daily_summary(self.db, "31/01/2027")
        with self.assertRaises(ValueError):
            reports.revenue_and_cash(self.db, TODAY, "2020-01-01")


if __name__ == "__main__":
    unittest.main()
