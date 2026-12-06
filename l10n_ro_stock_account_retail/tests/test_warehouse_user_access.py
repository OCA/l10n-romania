# Copyright (C) 2026 NextERP Romania
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo.tests import tagged

from .common import TestRetailCommon


@tagged("post_install", "-at_install")
class TestRetailWarehouseUserAccess(TestRetailCommon):
    """A warehouse user (Inventory / User, no accounting rights) validates a
    transfer from the depot into a store: the markup entry (378/4428) is
    booked by the transfer, not by the user, so it needs no accounting
    rights."""

    def test_warehouse_user_transfers_into_a_store(self):
        stock_user = self.env["res.users"].create(
            {
                "name": "Store warehouse user (test)",
                "login": "ro_retail_wh_user",
                "group_ids": [(6, 0, [self.env.ref("stock.group_stock_user").id])],
                "company_id": self.env.company.id,
                "company_ids": [(6, 0, [self.env.company.id])],
            }
        )
        self._set_initial_stock(self.location, self.product_retail, 10)

        self.env = self.env(user=stock_user)
        move = self._do_transfer(self.location, self.loc_mag1, self.product_retail, 4)
        self.env = self.env(su=True)

        self.assertEqual(move.state, "done")
        extra_move = self.env["account.move"].search(
            [("l10n_ro_extra_stock_move_id", "=", move.id)]
        )
        self.assertTrue(extra_move, "No retail markup move created")
        markup = 4 * (100.0 - self.product_retail.standard_price)
        self.assertEqual(
            self._lines_as_tuples(extra_move),
            sorted(
                [
                    (self.account_371_mag1.id, markup, 0.0),
                    (self.account_378_mag1.id, 0.0, markup),
                    (self.account_371_mag1.id, 4 * 19.0, 0.0),
                    (self.account_4428_mag1.id, 0.0, 4 * 19.0),
                ]
            ),
        )
