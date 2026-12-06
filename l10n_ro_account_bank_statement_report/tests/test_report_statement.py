# Copyright (C) 2026 NextERP Romania
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).


from odoo import Command
from odoo.tests import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon

REPORT = "l10n_ro_account_bank_statement_report.action_report_l10n_ro_account_statement"


@tagged("post_install", "-at_install")
class TestReportStatement(AccountTestInvoicingCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.l10n_ro_accounting = True
        cls.env.company.partner_id.lang = "en_US"
        cls.journal = cls.env["account.journal"].create(
            {"name": "Cash register", "code": "CSHT", "type": "cash"}
        )

    def _statement(self, balance_end_real):
        return self.env["account.bank.statement"].create(
            {
                "name": "CB TEST",
                "journal_id": self.journal.id,
                "balance_start": -1.0,
                "balance_end_real": balance_end_real,
                "line_ids": [
                    Command.create(
                        {
                            "journal_id": self.journal.id,
                            "date": "2026-12-01",
                            "amount": amount,
                            "payment_ref": f"line {amount}",
                        }
                    )
                    for amount in (-10.0, 0.5)
                ],
            }
        )

    def _render(self, statements):
        return (
            self.env["ir.actions.report"]
            ._render_qweb_html(REPORT, statements.ids)[0]
            .decode()
        )

    def test_closing_balance_is_the_computed_one(self):
        statement = self._statement(-16.0)
        self.assertEqual(statement.balance_end, -10.5)
        html = self._render(statement)
        self.assertIn("Cash Register", html)
        self.assertIn("10.50", html)
        # the balance counted at close is shown apart, with the difference
        self.assertIn("Counted closing balance", html)
        self.assertIn("16.00", html)
        self.assertIn("Difference", html)
        self.assertIn("5.50", html)

    def test_no_difference_rows_when_balances_match(self):
        statement = self._statement(-10.5)
        html = self._render(statement)
        self.assertIn("10.50", html)
        self.assertNotIn("Counted closing balance", html)

    def test_period_report_uses_computed_balance(self):
        statements = self._statement(-16.0) | self._statement(-10.5)
        html = self._render(statements)
        self.assertIn("Counted closing balance", html)
        self.assertIn("5.50", html)
