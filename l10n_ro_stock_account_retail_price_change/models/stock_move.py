# Copyright (C) 2026 NextERP Romania
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo import models
from odoo.exceptions import UserError
from odoo.tools.float_utils import float_compare


class StockMove(models.Model):
    _inherit = "stock.move"

    def _l10n_ro_retail_in_amounts(self, location, warehouse, qty):
        """Goods entering a shop whose shelf price is below cost.

        The reception is still refused - it would book a negative markup on
        378 - but instead of leaving the user to find the price to fix, a
        price change document is drafted with the minimum shelf price as the
        proposed price. The area manager approves it by posting it, which
        puts the new price on the shelf the retail way (PV, 371/378/4428),
        and the reception then goes through.
        """
        self.ensure_one()
        if (
            not warehouse.l10n_ro_retail_allow_negative_markup
            and self._l10n_ro_retail_return_amounts("in", qty) is None
        ):
            currency = self.company_id.currency_id
            cost_unit = abs(self.value) / qty if qty else 0.0
            prices = self.product_id._l10n_ro_get_retail_prices(
                warehouse=warehouse, company=self.company_id
            )
            markup_unit = prices["price_without_vat"] - cost_unit
            if (
                float_compare(markup_unit, 0.0, precision_rounding=currency.rounding)
                < 0
            ):
                minimum = self.product_id._l10n_ro_minimum_retail_price(
                    cost_unit, company=self.company_id, warehouse=warehouse
                )
                document = self._l10n_ro_propose_price_change(
                    location, warehouse, qty, minimum
                )
                raise UserError(
                    self.env._(
                        "The retail price of %(product)s in %(warehouse)s is "
                        "below cost.\n"
                        "Cost per unit: %(cost).2f\n"
                        "Shelf price (PVA, VAT included): %(price).2f\n"
                        "Proposed shelf price: %(minimum).2f\n\n"
                        "Price change %(document)s was drafted with the "
                        "proposed price. Once the area manager approves it "
                        "(Post), validate this reception again.",
                        product=self.product_id.display_name,
                        warehouse=warehouse.display_name,
                        cost=cost_unit,
                        price=prices["price_with_vat"],
                        minimum=minimum,
                        document=document,
                    )
                )
        return super()._l10n_ro_retail_in_amounts(location, warehouse, qty)

    def _l10n_ro_propose_price_change(self, location, warehouse, qty, price):
        """Draft the price change in its own transaction.

        The reception is rolled back by the error that follows, so the
        proposal is written on a separate cursor to outlive it. Returns the
        document's name.
        """
        self.ensure_one()
        with self.env.registry.cursor() as cr:
            return self._l10n_ro_draft_price_change(
                self.env(cr=cr, su=True), location, warehouse, qty, price
            )

    def _l10n_ro_draft_price_change(self, env, location, warehouse, qty, price):
        """Add the product to the shop's open draft at the proposed price.

        The line carries what is already on the shelf, not the quantity
        being received: the goods are not in yet, and posting revalues only
        the stock the markup ledger holds.
        """
        move = self.with_env(env)
        on_hand = sum(
            env["stock.quant"]
            .search(
                [
                    ("product_id", "=", move.product_id.id),
                    ("location_id", "child_of", location.id),
                ]
            )
            .mapped("quantity")
        )
        document = env["l10n.ro.retail.price.change"]._l10n_ro_open_draft(
            warehouse.with_env(env),
            [
                {
                    "product_id": move.product_id.id,
                    "location_id": location.id,
                    "quantity": on_hand,
                    "new_price_with_vat": price,
                }
            ],
        )
        document.message_post(
            body=env._(
                "%(product)s: shelf price below cost on reception "
                "%(picking)s, proposed %(price).2f.",
                product=move.product_id.display_name,
                picking=move.picking_id.name or move.reference or "",
                price=price,
            )
        )
        return document.name
