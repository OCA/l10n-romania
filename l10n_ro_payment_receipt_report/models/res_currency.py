# Copyright (C) 2026 NextERP Romania
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

import logging
import re

from odoo import models

_logger = logging.getLogger(__name__)

try:
    from num2words import num2words
except ImportError:  # pragma: no cover
    _logger.warning("The num2words python library is not installed.")
    num2words = None

# num2words writes the feminine "una" before "sută" / "mie", Romanian uses "o".
_RO_UNA_RE = re.compile(r"\buna (sută|mie)\b")


class ResCurrency(models.Model):
    _inherit = "res.currency"

    def l10n_ro_amount_to_text(self, amount, lang=None):
        """Amount in words for Romanian legal documents.

        For RON in a Romanian language the text is built with num2words, which
        knows the Romanian plurals ("un leu", "doi lei", "douăzeci de lei",
        "zece lei și un ban"). Any other currency or language falls back to the
        standard ``amount_to_text``.
        """
        self.ensure_one()
        lang = lang or self.env.lang or ""
        if num2words is None or self.name != "RON" or not lang.startswith("ro"):
            return self.with_context(lang=lang or None).amount_to_text(amount)
        text = num2words(self.round(amount), lang="ro", to="currency", currency="RON")
        return _RO_UNA_RE.sub(r"o \1", text)
