# Copyright (C) 2026 NextERP Romania
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo.tests import tagged

from .common import TestROStockCommon
from .test_internal_transfer_expense_account import (
    TestInternalTransferExpenseAccount as _T,
)


@tagged("post_install", "-at_install")
class TestWarehouseUserAccess(TestROStockCommon):
    """A warehouse user (Inventory / User, no accounting or purchase rights)
    validates a FIFO transfer between two warehouses with their own accounts.

    The transfer is split per price layer, each split carrying a value computed
    from the FIFO stack (``value_manual`` -> ``product.value``, Inventory
    Administrator only), and it posts a Romanian stock entry
    (``account.move``). Neither is typed by the user, so neither may require
    rights the warehouse user does not have.
    """

    # Same scenario helpers as the transfer test, without re-running its tests.
    _receive = _T._receive
    _transfer = _T._transfer
    _check_transfer_entry = _T._check_transfer_entry

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.account_valuation_wh2 = (
            cls.location1.l10n_ro_property_stock_valuation_account_id
        )
        cls.account_expense_wh2 = (
            cls.location1.l10n_ro_property_account_expense_location_id
        )
        cls.account_transfer = (
            cls.env.company.l10n_ro_property_stock_transfer_account_id
        )
        cls.location1.propagate_account()
        cls.stock_user = cls.env["res.users"].create(
            {
                "name": "Warehouse user (test)",
                "login": "ro_stock_wh_user",
                "group_ids": [(6, 0, [cls.env.ref("stock.group_stock_user").id])],
                "company_id": cls.env.company.id,
                "company_ids": [(6, 0, [cls.env.company.id])],
            }
        )

    def test_warehouse_user_validates_fifo_transfer_between_warehouses(self):
        self._receive(self.product_fifo, self.location1, 4.0, 100.0)
        self._receive(self.product_fifo, self.location1, 6.0, 150.0)
        self.assertFalse(self.stock_user.has_group("account.group_account_readonly"))

        self.env = self.env(user=self.stock_user)
        moves = self._transfer(self.product_fifo, self.location1, self.location, 10.0)
        self.env = self.env(su=True)

        self._check_transfer_entry(
            moves.with_env(self.env),
            1300.0,
            self.product_fifo.categ_id.property_stock_valuation_account_id,
        )
