# Copyright (C) 2026 NextERP Romania SRL
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo.tests import tagged

from odoo.addons.l10n_ro_stock_account.tests.common import TestROStockCommon
from odoo.addons.l10n_ro_stock_account_landed_cost.tests import (
    test_landed_cost_two_step_reception as lc_two_steps,
)


@tagged("post_install", "-at_install")
class TestPriceDifferenceLandedCost(
    lc_two_steps.TwoStepReceptionHelpers, TestROStockCommon
):
    """A reception with a transport landed cost, billed at another price.

    The transport is part of the stock value but not of the purchase price:
    the price difference is the bill against the received purchase value
    only (+100 below), not against purchase value plus transport (0).
    """

    @classmethod
    @TestROStockCommon.setup_country("ro")
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.l10n_ro_stock_acc_price_diff = True

    def test_price_difference_ignores_landed_cost(self):
        product = self.product_fifo
        purchase = self._lc_two_steps_purchase(product, 10.0, 100.0)
        in_move = self._lc_in_move(purchase)
        self._lc_validate(in_move.picking_id, 10.0)

        self.l10n_ro_cost_type = "normal"
        self._lc_landed_cost(False, in_move.picking_id, 100.0)
        self._lc_assert(in_move, 1100.0, "reception + transport")

        action = purchase.action_create_invoice()
        bill = self.env["account.move"].browse(action["res_id"])
        bill.invoice_line_ids.write({"price_unit": 110.0})
        line = bill.invoice_line_ids.filtered(lambda ln: ln.product_id == product)
        diff = line.l10n_ro_get_stock_valuation_difference()
        self.assertAlmostEqual(diff["value_diff"], 100.0, 2)
        self.assertAlmostEqual(diff["qty_diff"], 0.0, 2)
