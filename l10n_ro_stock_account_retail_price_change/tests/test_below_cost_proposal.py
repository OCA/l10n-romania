# Copyright (C) 2026 NextERP Romania
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.l10n_ro_stock_account_retail.tests.common import (
    TestRetailCommon,
)


@tagged("post_install", "-at_install")
class TestBelowCostProposal(TestRetailCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.StockMove = type(cls.env["stock.move"])
        cls.env["product.pricelist.item"].with_context(
            skip_retail_price_change=True
        ).create(
            {
                "pricelist_id": cls.pricelist_mag1.id,
                "applied_on": "0_product_variant",
                "product_id": cls.product_retail.id,
                "compute_price": "fixed",
                "fixed_price": 35.7,  # 30 net, against a cost of 50
            }
        )

    def _refused_reception(self):
        """Receive below cost; returns the proposals the refusal asked for.

        The proposal is written on its own cursor in production, which a
        test cannot see: it is recorded here and drafted on the test cursor.
        """
        proposals = []

        def propose(move, location, warehouse, qty, price):
            proposals.append((move.product_id, location, warehouse, price))
            return "PV/TEST"

        with (
            patch.object(self.StockMove, "_l10n_ro_propose_price_change", propose),
            self.assertRaisesRegex(UserError, "PV/TEST"),
            self.env.cr.savepoint(),
        ):
            self._do_purchase_receipt(self.warehouse_mag1, self.product_retail, 5, 50.0)
        # The refused reception is rolled back; drop what the cache kept.
        self.env.invalidate_all()
        return proposals

    def test_reception_below_cost_drafts_a_price_change(self):
        """A reception whose shelf price is under the cost asks for a price
        change at the minimum shelf price; once the area manager posts it
        the reception goes through with a non negative markup."""
        proposals = self._refused_reception()
        self.assertEqual(len(proposals), 1)
        product, location, warehouse, price = proposals[0]
        minimum = self.product_retail._l10n_ro_minimum_retail_price(
            50.0, company=self.env.company, warehouse=self.warehouse_mag1
        )
        self.assertAlmostEqual(price, minimum, places=2)
        self.assertGreater(price, 35.7)

        move = self.env["stock.move"].new({"product_id": product.id})
        name = move._l10n_ro_draft_price_change(self.env, location, warehouse, 5, price)
        document = self.env["l10n.ro.retail.price.change"].search([("name", "=", name)])
        self.assertEqual(document.state, "draft")
        document.action_post()
        self.assertEqual(document.state, "done")

        self._do_purchase_receipt(self.warehouse_mag1, self.product_retail, 5, 50.0)
        markup, _vat = self.env["l10n.ro.retail.markup.line"]._l10n_ro_carried(
            self.warehouse_mag1, self.product_retail, self.env.company
        )
        self.assertGreaterEqual(round(markup, 2), 0.0)

    def test_second_proposal_reuses_the_draft(self):
        move = self.env["stock.move"].new({"product_id": self.product_retail.id})
        for _attempt in range(2):
            move._l10n_ro_draft_price_change(
                self.env, self.loc_mag1, self.warehouse_mag1, 5, 60.0
            )
        documents = self.env["l10n.ro.retail.price.change"].search(
            [("warehouse_id", "=", self.warehouse_mag1.id), ("state", "=", "draft")]
        )
        self.assertEqual(len(documents), 1)
        self.assertEqual(len(documents.line_ids), 1)
