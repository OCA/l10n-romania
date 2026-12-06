# Copyright (C) 2026 NextERP Romania
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo import models


class ProductPricelist(models.Model):
    _inherit = "product.pricelist"

    def _get_applicable_rules_domain(self, products, date, **kwargs):
        """Leave out the rules holding the old price of a pending document.

        A draft Proces Verbal pins the price the shop still sells at, so the
        till and the shelf keep the old price until the document is posted.
        The price the shop has *decided on* - what the documents compare and
        what posting writes - is the one the pricelist answers without those
        pins, and it is asked for with ``l10n_ro_ignore_price_pins``.
        """
        domain = super()._get_applicable_rules_domain(products, date, **kwargs)
        if self.env.context.get("l10n_ro_ignore_price_pins"):
            domain = [*domain, ("l10n_ro_price_change_pin_id", "=", False)]
        return domain
