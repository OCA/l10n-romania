# Copyright (C) 2026 NextERP Romania
# Copyright (C) 2026 Dakai Soft SRL
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.l10n_ro_stock_account_retail.tests.common import TestRetailCommon


@tagged("post_install", "-at_install")
class TestRetailLandedCost(TestRetailCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.landed_cost_product = cls.env["product.product"].create(
            {
                "name": "Transport",
                "type": "service",
                "is_storable": False,
                "landed_cost_ok": True,
                "standard_price": 0.0,
            }
        )

    def _make_landed_cost(self, picking, amount):
        cost = self.env["stock.landed.cost"].create(
            {
                "company_id": self.env.company.id,
                "picking_ids": [(6, 0, picking.ids)],
                "account_journal_id": self.env.company.account_stock_journal_id.id,
                "cost_lines": [
                    (
                        0,
                        0,
                        {
                            "product_id": self.landed_cost_product.id,
                            "price_unit": amount,
                            "split_method": "equal",
                            "account_id": self.account_expense.id,
                        },
                    )
                ],
            }
        )
        cost.compute_landed_cost()
        return cost

    def _carried(self, warehouse, product):
        return self.env["l10n.ro.retail.markup.line"]._l10n_ro_carried(
            warehouse, product, self.env.company
        )

    def test_landed_cost_leaves_371_at_shelf_price(self):
        """A landed cost on goods in a shop must not move 371.

        The shelf price has not changed, so the value the shop carries has not
        changed either: what changes is the split. The cost goes up by the
        landed amount and the markup goes down by the same amount.
        """
        _po, move = self._do_purchase_receipt(
            self.warehouse_mag1, self.product_retail, 10, 50.0
        )
        markup_before, vat_before = self._carried(
            self.warehouse_mag1, self.product_retail
        )
        self.assertAlmostEqual(markup_before, 500.0, places=2)  # 10 * 50

        cost = self._make_landed_cost(move.picking_id, 100.0)
        cost.button_validate()

        markup_after, vat_after = self._carried(
            self.warehouse_mag1, self.product_retail
        )
        self.assertAlmostEqual(markup_after, 400.0, places=2)
        self.assertAlmostEqual(vat_after, vat_before, places=2)

        correction = cost.l10n_ro_retail_markup_line_ids
        self.assertTrue(correction, "No markup correction recorded")
        self.assertAlmostEqual(sum(correction.mapped("markup")), -100.0, places=2)
        self.assertEqual(correction.origin_type, "landed_cost")

        entry = correction.account_move_id
        self.assertTrue(entry, "No markup correction entry posted")
        self.assertEqual(
            sorted(
                (line.account_id.id, round(line.debit, 2), round(line.credit, 2))
                for line in entry.line_ids
            ),
            sorted(
                [
                    (self.account_378_mag1.id, 100.0, 0.0),
                    (self.account_371_mag1.id, 0.0, 100.0),
                ]
            ),
        )

    def test_landed_cost_beyond_the_markup_is_refused(self):
        """A landed cost bigger than the markup would leave the goods costing
        more than they are priced at, so it is refused with the shortfall."""
        _po, move = self._do_purchase_receipt(
            self.warehouse_mag1, self.product_retail, 10, 50.0
        )
        cost = self._make_landed_cost(move.picking_id, 900.0)
        with self.assertRaises(UserError):
            cost.button_validate()

    def test_landed_cost_beyond_the_markup_allowed_when_warehouse_permits(self):
        """A shop that sells below cost on purpose takes the negative markup."""
        self.warehouse_mag1.l10n_ro_retail_allow_negative_markup = True
        _po, move = self._do_purchase_receipt(
            self.warehouse_mag1, self.product_retail, 10, 50.0
        )
        cost = self._make_landed_cost(move.picking_id, 900.0)
        cost.button_validate()
        markup, _vat = self._carried(self.warehouse_mag1, self.product_retail)
        self.assertAlmostEqual(markup, -400.0, places=2)  # 500 - 900

    def test_landed_cost_outside_a_shop_is_left_alone(self):
        """Goods in a plain warehouse are valued at cost: nothing to rebalance."""
        _po, move = self._do_purchase_receipt(
            self.location.warehouse_id, self.product_retail, 10, 50.0
        )
        cost = self._make_landed_cost(move.picking_id, 100.0)
        cost.button_validate()
        self.assertFalse(cost.l10n_ro_retail_markup_line_ids)

    def test_a_cost_on_goods_partly_moved_on_is_given_back_once(self):
        """MAG1 receives, sends part to MAG2, then the transport invoice
        arrives.

        The reception line keeps the whole amount and a distributed line is
        created for the portion that moved on, so reading both at face value
        gave back the transferred portion twice: MAG1's 378 was relieved by
        the whole cost while its 371 had only kept the part that stayed.
        Each shop gives back exactly what its own 371 kept.
        """
        # A FIFO product, because that is where the Romanian stock accounting
        # tracks a move's destinations - and destination tracking is what
        # creates the distributed lines this is about.
        product = self.env["product.product"].create(
            {
                "name": "Marfa FIFO magazin",
                "is_storable": True,
                "categ_id": self.category_marfa_fifo.id,
                "list_price": 119.0,
                "standard_price": 50.0,
                "taxes_id": [(6, 0, self.tax_19.ids)],
            }
        )
        _po, move = self._do_purchase_receipt(self.warehouse_mag1, product, 10, 50.0)
        self._do_transfer(self.loc_mag1, self.loc_mag2, product, 4)

        markup_mag1_before, _vat = self._carried(self.warehouse_mag1, product)
        markup_mag2_before, _vat = self._carried(self.warehouse_mag2, product)

        cost = self._make_landed_cost(move.picking_id, 100.0)
        self.assertTrue(
            cost.l10n_ro_distributed_valuation_lines,
            "No distributed line was created, so this proves nothing",
        )
        cost.button_validate()

        markup_mag1_after, _vat = self._carried(self.warehouse_mag1, product)
        markup_mag2_after, _vat = self._carried(self.warehouse_mag2, product)

        # Six of the ten units stayed, so sixty of the hundred stayed with
        # them; the other forty went to MAG2 with the goods.
        self.assertAlmostEqual(markup_mag1_before - markup_mag1_after, 60.0, places=2)
        self.assertAlmostEqual(markup_mag2_before - markup_mag2_after, 40.0, places=2)
        # And the whole cost was given back once, not once and a bit.
        self.assertAlmostEqual(
            sum(cost.l10n_ro_retail_markup_line_ids.mapped("markup")),
            -100.0,
            places=2,
        )
        self.assertAlmostEqual(
            sum(cost.l10n_ro_retail_markup_line_ids.mapped("cost")), 100.0, places=2
        )

    def test_a_cost_on_goods_moved_into_a_shop_mapped_by_fiscal_position(self):
        """The depot receives, sends part into a shop, then the transport
        invoice arrives.

        The shop keeps its 371/378/4428 analytics only in the fiscal position
        of its warehouse, nothing on the location. The share of the cost that
        followed the goods has to leave the depot's 371 and land on the shop's,
        and the shop gives it back from its own markup. The transfer leg used
        to be mapped with the depot's position on both sides, so the share was
        dropped as 371 = 371 while the markup correction still took it off the
        shop's 371, which went negative.
        """
        product = self.env["product.product"].create(
            {
                "name": "Marfa FIFO depozit",
                "is_storable": True,
                "categ_id": self.category_marfa_fifo.id,
                "list_price": 119.0,
                "standard_price": 50.0,
                "taxes_id": [(6, 0, self.tax_19.ids)],
            }
        )
        Account = self.env["account.account"]
        stock_account = product.categ_id.property_stock_valuation_account_id
        shop_371 = stock_account.copy({"code": "371fp"})
        shop_378 = Account.create(
            {
                "code": "378fp",
                "name": "Adaos comercial FP (test)",
                "account_type": "asset_current",
                "company_ids": [(4, self.env.company.id)],
            }
        )
        shop_4428 = Account.create(
            {
                "code": "4428fp",
                "name": "TVA neexigibila FP (test)",
                "account_type": "liability_current",
                "company_ids": [(4, self.env.company.id)],
            }
        )
        position = self.env["account.fiscal.position"].create(
            {
                "name": "Magazin FP",
                "account_ids": [
                    (0, 0, {"account_src_id": src.id, "account_dest_id": dest.id})
                    for src, dest in (
                        (stock_account, shop_371),
                        (self.account_378, shop_378),
                        (self.account_4428, shop_4428),
                    )
                ],
            }
        )
        pricelist = self.env["product.pricelist"].create(
            {
                "name": "Retail pricelist FP",
                "currency_id": self.env.company.currency_id.id,
                "company_id": self.env.company.id,
            }
        )
        self.env["product.pricelist.item"].with_context(
            skip_retail_price_change=True
        ).create(
            {
                "pricelist_id": pricelist.id,
                "applied_on": "3_global",
                "compute_price": "discount",
                "base": "list_price",
            }
        )
        shop = self.env["stock.warehouse"].create(
            {
                "name": "Magazin FP",
                "code": "MAGFP",
                "l10n_ro_retail": True,
                "l10n_ro_retail_pricelist_id": pricelist.id,
                "l10n_ro_fiscal_position_id": position.id,
            }
        )
        depot = self.location.warehouse_id
        _po, move = self._do_purchase_receipt(depot, product, 10, 50.0)
        self._do_transfer(depot.lot_stock_id, shop.lot_stock_id, product, 4)

        def balance(account):
            lines = self.env["account.move.line"].search(
                [("account_id", "=", account.id), ("parent_state", "=", "posted")]
            )
            return sum(lines.mapped("balance"))

        shop_371_before = balance(shop_371)
        depot_371_before = balance(stock_account)
        shop_378_before = balance(shop_378)
        # The goods sit in the shop at shelf price, not on the depot's 371.
        self.assertAlmostEqual(shop_371_before, 4 * 119.0, places=2)

        cost = self._make_landed_cost(move.picking_id, 100.0)
        self.assertTrue(
            cost.l10n_ro_distributed_valuation_lines,
            "No distributed line was created, so this proves nothing",
        )
        cost.button_validate()

        # Six units stayed in the depot with sixty of the hundred; forty
        # followed the four units into the shop.
        self.assertAlmostEqual(balance(stock_account) - depot_371_before, 60.0, 2)
        # The shop's 371 stays at shelf price: the forty came in with the cost
        # and went out again with the markup correction.
        self.assertAlmostEqual(balance(shop_371), shop_371_before, places=2)
        self.assertGreaterEqual(balance(shop_371), 0.0)
        # The shop's markup carries the forty less (378 is a credit balance).
        self.assertAlmostEqual(balance(shop_378) - shop_378_before, 40.0, places=2)
        markup, _vat = self._carried(shop, product)
        self.assertAlmostEqual(
            sum(cost.l10n_ro_retail_markup_line_ids.mapped("markup")), -40.0, 2
        )
        self.assertTrue(markup >= 0.0)
