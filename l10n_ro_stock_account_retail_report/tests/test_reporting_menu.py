# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo.tests import TransactionCase, tagged

MODULE = "l10n_ro_stock_account_retail_report"


@tagged("post_install", "-at_install")
class TestRetailReportingMenu(TransactionCase):
    def test_retail_reports_grouped_under_retail_section(self):
        root = self.env.ref("l10n_ro_stock_account_retail.menu_retail_report_root")
        for xmlid in (
            "menu_stock_retail_report",
            "menu_stock_retail_report_wizard",
            "menu_retail_management_stock",
        ):
            menu = self.env.ref(f"{MODULE}.{xmlid}")
            self.assertEqual(menu.parent_id, root, xmlid)

    def test_no_menu_under_accounting(self):
        """The 14-3-14 report lives only in Inventory > Reporting > Retail."""
        menu_ids = (
            self.env["ir.model.data"]
            .search([("module", "=", MODULE), ("model", "=", "ir.ui.menu")])
            .mapped("res_id")
        )
        menus = self.env["ir.ui.menu"].browse(menu_ids)
        accounting = self.env.ref("account.menu_finance")
        self.assertFalse(
            menus.filtered(lambda m: m.parent_path.startswith(f"{accounting.id}/"))
        )
        self.assertFalse(
            self.env.ref(f"{MODULE}.menu_retail_management_account", False)
        )
        self.assertFalse(self.env.ref(f"{MODULE}.menu_l10n_ro_account_reports", False))
