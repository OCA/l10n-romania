# Copyright (C) 2026 Dakai Soft SRL
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html)

import logging
from datetime import timedelta

from odoo import fields

from .test_report_stock import TestStockReport

_logger = logging.getLogger(__name__)


class TestInternalTransfer(TestStockReport):
    def _period(self):
        now = fields.Datetime.now()
        return now - timedelta(days=5), now - timedelta(days=10), now - timedelta(days=1)

    def _totals(self, lines, location=None, account=None):
        if location:
            lines = lines.filtered(lambda line: line.location_id == location)
        if account:
            lines = lines.filtered(lambda line: line.account_id == account)
        return tuple(
            round(sum(lines.mapped(f)), 2)
            for f in ("quantity_in", "quantity_out", "quantity_final")
        )

    def _two_step_receipt(self, product, qty, date_dt):
        warehouse = self.env.ref("stock.warehouse0")
        warehouse.reception_steps = "two_steps"
        input_loc, stock = warehouse.wh_input_stock_loc_id, warehouse.lot_stock_id
        suppliers = self.env.ref("stock.stock_location_suppliers")
        self._done_move(product, qty, suppliers, input_loc, date_dt)  # IN
        self._done_move(product, qty, input_loc, stock, date_dt)  # STOR
        return input_loc, stock

    def test_storage_all_locations(self):
        """IN to Input, STOR to Stock, sheet on all locations: 10 in, not 20."""
        date_dt, date_from, date_to = self._period()
        self._two_step_receipt(self.product_1, 10, date_dt)
        lines = self._sheet_lines(self.product_1, date_from, date_to)
        _logger.info("SHEET toate locatiile in/out/final %s", self._totals(lines))
        self.assertEqual(self._totals(lines), (10, 0, 10))

    def test_storage_detailed(self):
        """Detailed by locations: each location keeps its own in / out."""
        date_dt, date_from, date_to = self._period()
        input_loc, stock = self._two_step_receipt(self.product_1, 10, date_dt)
        lines = self._sheet_lines(self.product_1, date_from, date_to, detailed=True)
        _logger.info(
            "SHEET detaliat Input %s Stock %s total %s",
            self._totals(lines, input_loc),
            self._totals(lines, stock),
            self._totals(lines),
        )
        self.assertEqual(self._totals(lines, input_loc), (10, 10, 0))
        self.assertEqual(self._totals(lines, stock), (10, 0, 10))

    def test_storage_on_stock(self):
        """Sheet on Stock only: the storage transfer is its input."""
        date_dt, date_from, date_to = self._period()
        _input, stock = self._two_step_receipt(self.product_1, 10, date_dt)
        lines = self._sheet_lines(self.product_1, date_from, date_to, location=stock)
        _logger.info("SHEET Stock in/out/final %s", self._totals(lines))
        self.assertEqual(self._totals(lines), (10, 0, 10))

    def test_transfer_to_own_account_kept(self):
        """Stock -> Marfa (own account) on all locations: out of 371, in Marfa."""
        date_dt, date_from, date_to = self._period()
        account_marfa, location_marfa = self._create_location_marfa()
        suppliers = self.env.ref("stock.stock_location_suppliers")
        self._done_move(self.product_1, 10, suppliers, self.location, date_dt)
        self._done_move(self.product_1, 4, self.location, location_marfa, date_dt)
        lines = self._sheet_lines(self.product_1, date_from, date_to)
        _logger.info(
            "SHEET cont propriu 371 %s marfa %s",
            self._totals(lines, account=self.account_valuation),
            self._totals(lines, account=account_marfa),
        )
        self.assertEqual(self._totals(lines, account=self.account_valuation), (10, 4, 6))
        self.assertEqual(self._totals(lines, account=account_marfa), (4, 0, 4))
