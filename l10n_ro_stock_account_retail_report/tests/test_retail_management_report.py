# Copyright (C) 2026 NextERP Romania
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from datetime import date

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.l10n_ro_stock_account_retail.tests.common import TestRetailCommon


@tagged("post_install", "-at_install")
class TestRetailManagementReport(TestRetailCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Wizard = cls.env["l10n.ro.stock.retail.management.wizard"]

    def _ledger(self, day, origin, cost, markup, vat, qty=0.0, ref="X"):
        return (
            self.env["l10n.ro.retail.markup.line"]
            .sudo()
            .create(
                {
                    "company_id": self.env.company.id,
                    "date": day,
                    "product_id": self.product_retail.id,
                    "location_id": self.loc_mag1.id,
                    "quantity": qty,
                    "cost": cost,
                    "markup": markup,
                    "vat": vat,
                    "origin_type": origin,
                    "reference": ref,
                }
            )
        )

    def _wizard(self, date_from, date_to, warehouse=None):
        return self.Wizard.create(
            {
                "warehouse_id": (warehouse or self.warehouse_mag1).id,
                "date_from": date_from,
                "date_to": date_to,
            }
        )

    # -- classification -------------------------------------------------
    def _row(self, **kw):
        row = {
            "date": date(2026, 12, 1),
            "origin_type": "move",
            "reference": "REF",
            "quantity": 1.0,
            "retail_value": 10.0,
            "picking_name": "WH/IN/1",
            "picking_code": "incoming",
            "pos_session_id": False,
            "src_usage": "supplier",
            "dst_usage": "internal",
        }
        row.update(kw)
        return row

    def test_classify_documents(self):
        classify = self.Wizard._classify
        cases = [
            ({}, "reception"),
            ({"quantity": -1, "retail_value": -10}, "supplier_return"),
            ({"picking_code": "internal"}, "transfer_in"),
            ({"picking_code": "internal", "quantity": -1}, "transfer_out"),
            ({"picking_code": "outgoing", "quantity": -1}, "delivery"),
            ({"picking_code": "outgoing"}, "customer_return"),
            ({"pos_session_id": 1, "quantity": -1}, "pos_sale"),
            ({"pos_session_id": 1}, "pos_return"),
            (
                {"picking_code": None, "src_usage": "inventory", "quantity": 2},
                "inventory_gain",
            ),
            (
                {"picking_code": None, "dst_usage": "inventory", "quantity": -2},
                "inventory_loss",
            ),
            ({"origin_type": "price_change"}, "price_increase"),
            ({"origin_type": "price_change", "retail_value": -3}, "price_decrease"),
            ({"origin_type": "opening"}, "opening"),
        ]
        for values, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(classify(self._row(**values))[0], expected)

    def test_pos_sales_are_grouped_per_day(self):
        classify = self.Wizard._classify
        first = classify(self._row(pos_session_id=1, quantity=-1, picking_name="A"))
        second = classify(self._row(pos_session_id=2, quantity=-1, picking_name="B"))
        self.assertEqual(first[1], second[1])

    # -- figures --------------------------------------------------------
    def test_balances_from_the_ledger(self):
        self._ledger("2026-11-15", "opening", 100, 50, 30, qty=2, ref="OPEN")
        self._ledger("2026-12-02", "price_change", 0, 8, 2, ref="PV/1")
        self._ledger("2026-12-03", "price_change", 0, -4, -1, ref="PV/2")
        self._ledger("2026-12-20", "price_change", 0, 40, 10, ref="PV/LATE")
        data = self._wizard("2026-12-01", "2026-12-10")._report_data()
        self.assertEqual(data["opening"], 180.0)
        self.assertEqual(
            [(d["kind"], d["amount"]) for d in data["entries"]],
            [("price_increase", 10.0)],
        )
        self.assertEqual(
            [(d["kind"], d["amount"]) for d in data["exits"]],
            [("price_decrease", 5.0)],
        )
        self.assertEqual(data["closing"], 185.0)
        self.assertEqual(data["closing"], data["ledger_closing"])

    def test_pdf_renders(self):
        self._ledger("2026-12-02", "opening", 10, 5, 3, qty=1, ref="OPEN")
        self.env.company.external_report_layout_id = self.env.ref(
            "web.external_layout_standard"
        )
        wizard = self._wizard("2026-12-01", "2026-12-31")
        html, _type = self.env["ir.actions.report"]._render_qweb_html(
            "l10n_ro_stock_account_retail_report.action_report_retail_management",
            wizard.ids,
        )
        self.assertIn(b"OPEN", html)
        self.assertEqual(wizard.action_print()["type"], "ir.actions.report")

    def test_dates_must_be_ordered(self):
        with self.assertRaises(UserError):
            self._wizard("2026-12-10", "2026-12-01")

    # -- reconciliation -------------------------------------------------
    def test_reconciliation_uses_the_shop_accounts(self):
        """Each shop is compared on its own 371/378/4428, resolved per
        (location, product) row: the other shop's accounts never show up
        and the ledger matches the general ledger."""
        self._set_initial_stock(self.loc_mag1, self.product_retail, 10)
        self._set_initial_stock(self.loc_mag2, self.product_retail, 3)
        today = fields.Date.context_today(self.Wizard)
        data = self._wizard(today, today)._report_data()
        rows = {row["code"]: row for row in data["reconciliation"]}
        self.assertEqual(set(rows), {"371", "378", "4428"})
        self.assertIn("371mag1", rows["371"]["account"])
        self.assertIn("378mag1", rows["378"]["account"])
        self.assertIn("4428mag1", rows["4428"]["account"])
        self.assertAlmostEqual(rows["371"]["ledger"], 1190.0, places=2)
        self.assertAlmostEqual(rows["378"]["ledger"], 500.0, places=2)
        self.assertAlmostEqual(rows["4428"]["ledger"], 190.0, places=2)
        for row in rows.values():
            self.assertFalse(row["shared"])
            self.assertAlmostEqual(row["difference"], 0.0, places=2)
        self.assertAlmostEqual(data["closing"], 1190.0, places=2)

    def test_reconciliation_skips_non_stock_accounts(self):
        """A product whose category stock account is not a 371 (a deposit
        kept on a liability account) never gets a reconciliation row."""
        deposit_account = self.env["account.account"].create(
            {
                "name": "Deposits",
                "code": "4629dep",
                "account_type": "liability_current",
                "reconcile": True,
            }
        )
        category = self.product_retail.categ_id.copy(
            {"property_stock_valuation_account_id": deposit_account.id}
        )
        deposit = self.env["product.product"].create(
            {"name": "Deposit", "is_storable": True, "categ_id": category.id}
        )
        self._set_initial_stock(self.loc_mag1, self.product_retail, 10)
        self.env["l10n.ro.retail.markup.line"].sudo().create(
            {
                "company_id": self.env.company.id,
                "date": fields.Date.context_today(self.Wizard),
                "product_id": deposit.id,
                "location_id": self.loc_mag1.id,
                "quantity": 5,
                "cost": 2.5,
                "markup": 0.0,
                "vat": 0.0,
                "origin_type": "move",
                "reference": "DEPOSIT",
            }
        )
        today = fields.Date.context_today(self.Wizard)
        rows = self._wizard(today, today)._report_data()["reconciliation"]
        self.assertEqual({row["code"] for row in rows}, {"371", "378", "4428"})
        self.assertFalse(
            [row for row in rows if deposit_account.code in row["account"]]
        )
