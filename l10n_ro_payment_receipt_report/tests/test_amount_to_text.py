# Copyright (C) 2026 NextERP Romania
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).


from odoo.tests import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged("post_install", "-at_install")
class TestAmountToText(AccountTestInvoicingCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["res.lang"]._activate_lang("ro_RO")
        cls.ron = cls.env.ref("base.RON")
        cls.ron.active = True
        cls.eur = cls.env.ref("base.EUR")
        cls.eur.active = True

    def test_ron_in_romanian(self):
        expected = {
            1: "un leu",
            2: "doi lei",
            10: "zece lei",
            20: "douăzeci de lei",
            10.01: "zece lei și un ban",
            100: "o sută de lei",
            119: "o sută nouăsprezece lei",
            1000: "o mie de lei",
            1234.56: "o mie două sute treizeci și patru de lei "
            "și cincizeci și șase de bani",
            2000: "două mii de lei",
            100000: "o sută de mii de lei",
            12000: "douăsprezece mii de lei",
            119000: "o sută nouăsprezece mii de lei",
            2000000: "două milioane de lei",
            1000000.02: "un milion de lei și doi bani",
        }
        for amount, text in expected.items():
            with self.subTest(amount=amount):
                self.assertEqual(self.ron.l10n_ro_amount_to_text(amount, "ro_RO"), text)

    def test_language_from_context(self):
        ron = self.ron.with_context(lang="ro_RO")
        self.assertEqual(ron.l10n_ro_amount_to_text(10), "zece lei")

    def test_other_currency_or_language_keeps_odoo_text(self):
        self.assertEqual(
            self.eur.l10n_ro_amount_to_text(10, "ro_RO"),
            self.eur.with_context(lang="ro_RO").amount_to_text(10),
        )
        self.assertEqual(
            self.ron.l10n_ro_amount_to_text(10, "en_US"),
            self.ron.with_context(lang="en_US").amount_to_text(10),
        )

    def test_disposal_rendered_in_romanian(self):
        company = self.env.company
        company.country_id = self.env.ref("base.ro")
        company.currency_id = self.ron
        company.partner_id.lang = "ro_RO"
        journal = self.env["account.journal"].create(
            {"name": "Casa", "code": "CSHT", "type": "cash", "currency_id": self.ron.id}
        )
        line = self.env["account.bank.statement.line"].create(
            {
                "journal_id": journal.id,
                "date": "2026-12-01",
                "amount": -10.0,
                "payment_ref": "cash out",
                "partner_id": self.partner_a.id,
            }
        )
        html = (
            self.env["ir.actions.report"]
            ._render_qweb_html(
                "l10n_ro_payment_receipt_report.action_report_bank_statement_line_payment",
                line.ids,
            )[0]
            .decode()
        )
        self.assertIn("zece lei", html)
        self.assertNotIn("Zece Leu", html)
