# Copyright (C) 2026 NextERP Romania
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo import models

_UNITS = [
    "zero",
    "unu",
    "doi",
    "trei",
    "patru",
    "cinci",
    "șase",
    "șapte",
    "opt",
    "nouă",
]
_TEENS = [
    "zece",
    "unsprezece",
    "doisprezece",
    "treisprezece",
    "paisprezece",
    "cincisprezece",
    "șaisprezece",
    "șaptesprezece",
    "optsprezece",
    "nouăsprezece",
]
_TENS = [
    "",
    "",
    "douăzeci",
    "treizeci",
    "patruzeci",
    "cincizeci",
    "șaizeci",
    "șaptezeci",
    "optzeci",
    "nouăzeci",
]
# (value, singular, plural) for the scale words, all feminine or neuter
_SCALES = [
    (10**9, "un miliard", "miliarde"),
    (10**6, "un milion", "milioane"),
    (10**3, "o mie", "mii"),
]


def _below_100(n, feminine):
    if n < 10:
        if n == 2 and feminine:
            return "două"
        return _UNITS[n]
    if n < 20:
        if n == 12 and feminine:
            return "douăsprezece"
        return _TEENS[n - 10]
    tens, unit = divmod(n, 10)
    if not unit:
        return _TENS[tens]
    return f"{_TENS[tens]} și {_below_100(unit, feminine)}"


def _below_1000(n, feminine):
    hundreds, rest = divmod(n, 100)
    words = []
    if hundreds == 1:
        words.append("o sută")
    elif hundreds:
        words.append(f"{_below_100(hundreds, True)} sute")
    if rest or not hundreds:
        words.append(_below_100(rest, feminine))
    return " ".join(words)


def _needs_de(n):
    """Romanian puts "de" between a number and the noun from 20 on, unless
    the last two digits are 1-19 ("o sută nouăsprezece lei")."""
    rest = n % 100
    return n >= 20 and (rest == 0 or rest >= 20)


def _cardinal(n, feminine=False):
    if not n:
        return _UNITS[0]
    words = []
    for value, singular, plural in _SCALES:
        count, n = divmod(n, value)
        if count == 1:
            words.append(singular)
        elif count:
            de = "de " if _needs_de(count) else ""
            words.append(f"{_cardinal(count, True)} {de}{plural}")
    if n:
        words.append(_below_1000(n, feminine))
    return " ".join(words)


def _count_noun(n, singular_form, plural):
    if n == 1:
        return singular_form
    de = "de " if _needs_de(n) else ""
    return f"{_cardinal(n)} {de}{plural}"


class ResCurrency(models.Model):
    _inherit = "res.currency"

    def l10n_ro_amount_to_text(self, amount, lang=None):
        """Amount in words for Romanian legal documents.

        For RON in a Romanian language the text is built here with the
        Romanian plurals ("un leu", "doi lei", "douăzeci de lei", "zece lei
        și un ban"); num2words gets several of them wrong depending on its
        version. Any other currency or language falls back to the standard
        ``amount_to_text``.
        """
        self.ensure_one()
        lang = lang or self.env.lang or ""
        if self.name != "RON" or not lang.startswith("ro"):
            return self.with_context(lang=lang or None).amount_to_text(amount)
        cents = round(abs(self.round(amount)) * 100)
        lei, bani = divmod(cents, 100)
        text = _count_noun(lei, "un leu", "lei")
        if bani:
            text += " și " + _count_noun(bani, "un ban", "bani")
        return text
