# Copyright (C) 2022 NextERP Romania
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

import logging
import os
from contextlib import closing

from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.l10n_ro_stock_account.tests.common import TestROStockCommon

_logger = logging.getLogger(__name__)


@tagged("post_install", "-at_install")
class TestStockReceptionInProgress(TestROStockCommon):
    @classmethod
    @TestROStockCommon.setup_country("ro")
    def setUpClass(cls):
        super().setUpClass()
        cls.log_checks = False
        cls.l10n_ro_approved_price_difference = True
        cls.env.company.l10n_ro_stock_acc_price_diff = True
        # Account used to hold the value of the goods while the reception is
        # in progress (Romanian account 327 "Goods being received").
        cls.acc_327 = cls.env["account.account"].search(
            [
                ("code", "=", "327000"),
                ("company_ids", "in", cls.env.company.id),
            ],
            limit=1,
        )
        if not cls.acc_327:
            cls.acc_327 = cls.env["account.account"].create(
                {
                    "code": "327000",
                    "name": "Marfuri in curs de aprovizionare",
                    "account_type": "asset_current",
                    "company_ids": [(6, 0, cls.env.company.ids)],
                }
            )
        cls.account_valuation.l10n_ro_reception_in_progress_account_id = cls.acc_327

    def test_reception_in_progress(self):
        module_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        filename = "test_reception_in_progress.csv"
        test_cases = self.read_test_cases_from_csv_file(filename, module_dir=module_dir)
        for _key, case in test_cases.items():
            _logger.info(
                "Running test case: %s - %s", case.get("code"), case.get("name")
            )
            with self.subTest(case=case), closing(self.cr.savepoint()):
                self.run_test_case(case)

    def _create_po(self, qty=10, price=100):
        purchase = self.env["purchase.order"].create(
            {
                "partner_id": self.supplier_1.id,
                "order_line": [
                    (
                        0,
                        0,
                        {
                            "product_id": self.product_fifo.id,
                            "product_qty": qty,
                            "price_unit": price,
                        },
                    )
                ],
            }
        )
        purchase.button_confirm()
        return purchase

    def _rip_bill(self, purchase, qty=None):
        action = purchase.action_create_reception_in_progress_invoice()
        bill = self.env["account.move"].browse(action["res_id"])
        if qty is not None:
            bill.invoice_line_ids.filtered("product_id").quantity = qty
        bill.invoice_date = purchase.date_order
        bill.action_post()
        return bill

    def _receive_qty(self, purchase, qty):
        picking = purchase.picking_ids.filtered(lambda p: p.state != "done")[0]
        picking.move_ids._set_quantity_done(qty)
        picking.move_ids.picked = True
        res = picking.with_context(
            skip_backorder=qty < picking.move_ids.product_uom_qty
        ).button_validate()
        if isinstance(res, dict) and res.get("res_model"):
            self.env[res["res_model"]].with_context(**res["context"]).create(
                {}
            ).process()
        return picking

    def _product_line(self, bill):
        return bill.invoice_line_ids.filtered("product_id")

    def test_two_partial_bills_then_full_receipt(self):
        purchase = self._create_po(qty=10)
        self.assertTrue(purchase.l10n_ro_can_create_reception_in_progress_invoice)

        bill1 = self._rip_bill(purchase, qty=4)
        self.assertEqual(self._product_line(bill1).quantity, 4)
        self.assertEqual(self._product_line(bill1).account_id, self.acc_327)
        self.assertTrue(purchase.l10n_ro_can_create_reception_in_progress_invoice)

        bill2 = self._rip_bill(purchase)
        self.assertEqual(self._product_line(bill2).quantity, 6)
        self.assertEqual(self._product_line(bill2).account_id, self.acc_327)
        self.assertEqual(purchase.order_line.qty_invoiced, 10)
        # Everything billed: button hidden and a new RIP bill is refused.
        self.assertFalse(purchase.l10n_ro_can_create_reception_in_progress_invoice)
        with self.assertRaises(UserError):
            purchase.action_create_reception_in_progress_invoice()

        self._receive_qty(purchase, 10)
        self.assertEqual(purchase.order_line.qty_received, 10)
        self.assertFalse(purchase.l10n_ro_can_create_reception_in_progress_invoice)
        # The standard bill after receipt has nothing left to bill.
        self.assertEqual(purchase.order_line.qty_to_invoice, 0)
        self.assertEqual(purchase.invoice_status, "invoiced")
        # Odoo 19 always opens a bill; it must not bill anything again.
        purchase.action_create_invoice()
        new_bill = purchase.invoice_ids - bill1 - bill2
        self.assertFalse(any(self._product_line(new_bill).mapped("quantity")))
        self.assertEqual(purchase.order_line.qty_invoiced, 10)
        # Account 327 is fully cleared by the receipt.
        balance = sum(
            self.env["account.move.line"]
            .search(
                [
                    ("account_id", "=", self.acc_327.id),
                    ("parent_state", "=", "posted"),
                ]
            )
            .mapped("balance")
        )
        self.assertAlmostEqual(balance, 0)

    def test_draft_bill_counts_as_billed(self):
        purchase = self._create_po(qty=10)
        action = purchase.action_create_reception_in_progress_invoice()
        bill = self.env["account.move"].browse(action["res_id"])
        self._product_line(bill).quantity = 3
        bill2 = self.env["account.move"].browse(
            purchase.action_create_reception_in_progress_invoice()["res_id"]
        )
        self.assertEqual(self._product_line(bill2).quantity, 7)

    def test_partial_receipt_keeps_button(self):
        purchase = self._create_po(qty=10)
        self._rip_bill(purchase, qty=4)
        self._receive_qty(purchase, 4)
        self.assertEqual(purchase.order_line.qty_received, 4)
        self.assertTrue(purchase.l10n_ro_can_create_reception_in_progress_invoice)
        bill2 = self._rip_bill(purchase)
        self.assertEqual(self._product_line(bill2).quantity, 6)
        self.assertEqual(self._product_line(bill2).account_id, self.acc_327)
        self.assertFalse(purchase.l10n_ro_can_create_reception_in_progress_invoice)
