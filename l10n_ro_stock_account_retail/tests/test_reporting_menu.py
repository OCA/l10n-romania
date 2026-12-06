# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestRetailReportingMenu(TransactionCase):
    def test_retail_section_under_inventory_reporting(self):
        root = self.env.ref("l10n_ro_stock_account_retail.menu_retail_report_root")
        self.assertEqual(root.parent_id, self.env.ref("stock.menu_warehouse_report"))
        self.assertFalse(root.action)
        ledger = self.env.ref("l10n_ro_stock_account_retail.menu_retail_markup_line")
        self.assertEqual(ledger.parent_id, root)

    def test_retail_section_translated(self):
        self.env["res.lang"]._activate_lang("ro_RO")
        self.env["ir.module.module"]._load_module_terms(
            ["l10n_ro_stock_account_retail"], ["ro_RO"], overwrite=True
        )
        root = self.env.ref("l10n_ro_stock_account_retail.menu_retail_report_root")
        self.assertEqual(root.with_context(lang="ro_RO").name, "Retail")
