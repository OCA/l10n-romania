# Copyright 2026 NextERP Romania
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html)

from odoo import Command
from odoo.tests import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged("post_install", "-at_install")
class TestEditCurrencyRate(AccountTestInvoicingCommon):
    @classmethod
    @AccountTestInvoicingCommon.setup_country("ro")
    def setUpClass(cls):
        super().setUpClass()
        cls.eur = cls.env.ref("base.EUR")
        cls.eur.active = True

    def test_invoice_rate_reprices_lines(self):
        invoice = self.env["account.move"].create(
            {
                "move_type": "out_invoice",
                "partner_id": self.partner_a.id,
                "invoice_date": "2026-01-15",
                "invoice_line_ids": [
                    Command.create(
                        {
                            "product_id": self.product_a.id,
                            "quantity": 1,
                            "price_unit": 500.0,
                            "tax_ids": [Command.clear()],
                        }
                    )
                ],
            }
        )
        self.assertEqual(invoice.currency_id, invoice.company_id.currency_id)
        # On 20.0 the rate is edited through the exchange rate widget, the
        # field itself is invisible on the form: run the onchange on a draft
        # copy of the invoice, as the web client does.
        draft = invoice.new(origin=invoice)
        draft.currency_id = self.eur
        draft.invoice_currency_rate = 0.2
        draft._onchange_currency_rate_to_invoice_line()
        self.assertAlmostEqual(draft.invoice_line_ids.price_unit, 100.0)
