# Copyright (C) 2026 NextERP Romania
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo.tests import tagged

from odoo.addons.l10n_ro_stock_account_retail.tests.common import (
    TestRetailCommon,
)


@tagged("post_install", "-at_install")
class TestRetailPriceChangePin(TestRetailCommon):
    """A new sale price reaches the shelf when the Proces Verbal is posted."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Doc = cls.env["l10n.ro.retail.price.change"]
        cls._set_initial_stock(cls, cls.loc_mag1, cls.product_retail, 10)
        cls._set_initial_stock(cls, cls.loc_mag2, cls.product_retail, 5)

    def _shelf(self, warehouse):
        return self.product_retail._l10n_ro_get_retail_price(warehouse=warehouse)

    def _draft(self, warehouse):
        return self.Doc.search(
            [("warehouse_id", "=", warehouse.id), ("state", "=", "draft")]
        )

    def _pins(self, warehouse):
        return self.env["product.pricelist.item"].search(
            [
                ("pricelist_id", "=", warehouse.l10n_ro_retail_pricelist_id.id),
                ("product_id", "=", self.product_retail.id),
                ("l10n_ro_price_change_pin_id", "!=", False),
            ]
        )

    def test_new_sale_price_waits_for_the_document(self):
        self.product_retail.product_tmpl_id.list_price = 135.0
        for warehouse in (self.warehouse_mag1, self.warehouse_mag2):
            doc = self._draft(warehouse)
            self.assertEqual(len(doc), 1)
            self.assertAlmostEqual(doc.line_ids.new_price_with_vat, 135.0)
            self.assertAlmostEqual(doc.line_ids.old_price_with_vat, 119.0)
            # The till and the label still read the old price.
            self.assertAlmostEqual(self._shelf(warehouse), 119.0)
            self.assertEqual(self._pins(warehouse).l10n_ro_price_change_pin_id, doc)

    def test_shops_take_the_price_independently(self):
        self.product_retail.product_tmpl_id.list_price = 135.0
        doc_mag1 = self._draft(self.warehouse_mag1)
        doc_mag1.action_post()
        self.assertEqual(doc_mag1.state, "done")
        self.assertAlmostEqual(self._shelf(self.warehouse_mag1), 135.0)
        self.assertFalse(self._pins(self.warehouse_mag1))
        # The formula answers the new price, so no fixed rule is left behind.
        self.assertFalse(
            self.env["product.pricelist.item"].search(
                [
                    ("pricelist_id", "=", self.pricelist_mag1.id),
                    ("product_id", "=", self.product_retail.id),
                ]
            )
        )
        # MAG2 has not posted yet.
        self.assertAlmostEqual(self._shelf(self.warehouse_mag2), 119.0)
        self._draft(self.warehouse_mag2).action_post()
        self.assertAlmostEqual(self._shelf(self.warehouse_mag2), 135.0)

    def test_second_change_tops_up_the_draft_and_keeps_the_old_pin(self):
        self.product_retail.product_tmpl_id.list_price = 135.0
        self.product_retail.product_tmpl_id.list_price = 140.0
        doc = self._draft(self.warehouse_mag1)
        self.assertEqual(len(doc), 1)
        self.assertAlmostEqual(doc.line_ids.new_price_with_vat, 140.0)
        self.assertEqual(len(self._pins(self.warehouse_mag1)), 1)
        self.assertAlmostEqual(self._shelf(self.warehouse_mag1), 119.0)
        doc.action_post()
        self.assertAlmostEqual(self._shelf(self.warehouse_mag1), 140.0)

    def test_nightly_reconciliation_keeps_the_pin(self):
        self.product_retail.product_tmpl_id.list_price = 135.0
        doc = self._draft(self.warehouse_mag1)
        self.Doc._cron_reconcile_shelf_prices()
        self.assertEqual(self._draft(self.warehouse_mag1), doc)
        self.assertAlmostEqual(doc.line_ids.new_price_with_vat, 135.0)
        self.assertAlmostEqual(self._shelf(self.warehouse_mag1), 119.0)

    def test_cancelled_draft_keeps_the_old_price(self):
        self.product_retail.product_tmpl_id.list_price = 135.0
        doc = self._draft(self.warehouse_mag1)
        pin = self._pins(self.warehouse_mag1)
        doc.action_cancel()
        self.assertTrue(pin.exists())
        self.assertFalse(pin.l10n_ro_price_change_pin_id)
        self.assertAlmostEqual(self._shelf(self.warehouse_mag1), 119.0)
        # Label and stock agree, so the reconciliation finds nothing to do.
        self.Doc._cron_reconcile_shelf_prices()
        self.assertFalse(self._draft(self.warehouse_mag1))

    def test_shop_without_stock_takes_the_price_at_once(self):
        product = self.env["product.product"].create(
            {
                "name": "Produs fara stoc",
                "is_storable": True,
                "categ_id": self.category_marfa_avg.id,
                "list_price": 119.0,
                "taxes_id": [(6, 0, self.tax_19.ids)],
            }
        )
        product.product_tmpl_id.list_price = 135.0
        self.assertFalse(self.Doc.search([("line_ids.product_id", "=", product.id)]))
        self.assertAlmostEqual(
            product._l10n_ro_get_retail_price(warehouse=self.warehouse_mag1), 135.0
        )
