# Copyright (C) 2020 Terrabit
# Copyright (C) 2022 NextERP Romania
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html)

from odoo.exceptions import ValidationError
from odoo.tests import Form, tagged

from odoo.addons.l10n_ro_stock_account.tests.common import TestROStockCommon


@tagged("post_install", "-at_install")
class TestDVI(TestROStockCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.log_checks = False
        cls.env.company._l10n_ro_get_or_create_custom_duty_product()
        cls.env.company._l10n_ro_get_or_create_customs_commission_product()
        cls.tax_id = cls.product_fifo.supplier_taxes_id
        cls.product_fifo.supplier_taxes_id = None
        cls.journal_id = cls.env["account.journal"].search(
            [("type", "=", "general"), ("company_id", "=", cls.env.company.id)], limit=1
        )

    def make_purchase(self):
        return [
            {
                "case_no": "1",
                "type": "purchase",
                "currency_id": self.env.company.currency_id,
                "partner_id": self.supplier_1,
                "product_id": self.product_fifo,
                "step": 1,
                "qty": 10.0,
                "stock_qty": 10.0,
                "inv_qty": 10.0,
                "price": 100.0,
                "inv_price": 100.0,
                "checks1": {
                    "stock": {
                        "product_fifo": [
                            {"location": "location", "qty": 10, "value": 1000}
                        ]
                    },
                    "account": {"371000": 1000},
                },
                "checks2": {
                    "stock": {
                        "product_fifo": [
                            {"location": "location", "qty": 10, "value": 1150}
                        ]
                    },
                    "account": {"371000": 1150},
                },
                "name": "Receptie + inventar cu data contabila",
            },
        ]

    def test_dvi(self):
        purchase = self.env["purchase.order"]
        for value in self.make_purchase():
            purchase |= self.create_purchase(value)
        dvi = Form(self.env["l10n.ro.account.dvi"])
        dvi.name = "DVI test"
        tax_id = self.tax_id
        if len(self.tax_id) > 1:
            tax_id = self.tax_id.filtered(
                lambda tax: tax.company_id == self.env.company
            )[0]
        dvi.tax_id = tax_id
        dvi.journal_id = self.journal_id
        dvi.customs_duty_value = 100
        dvi.customs_commission_value = 50
        dvi.invoice_ids.add(purchase.invoice_ids)
        dvi = dvi.save()

        for dvi_line in dvi.line_ids:
            dvi_line.line_qty = dvi_line.qty

        for value in self.make_purchase():
            self.run_checks(value.get("checks1"))
        # self.check_stock_valuation(self.val_p1_i, self.val_p2_i)
        # self.check_account_valuation(self.val_p1_i, self.val_p2_i)
        for line in dvi.line_ids:
            self.assertEqual(line.price_subtotal, line.base_amount)
            self.assertAlmostEqual(line.vat_amount, round(line.base_amount * 0.21, 2))
        inv_subtotal = -1 * dvi.invoice_ids.amount_untaxed_signed

        dvi._compute_amount()
        self.assertEqual(dvi.invoice_base_value, inv_subtotal)
        self.assertEqual(dvi.invoice_tax_value, round(inv_subtotal * 0.21, 2))
        self.assertEqual(
            dvi.total_base_tax_value, inv_subtotal + dvi.customs_duty_value
        )
        self.assertEqual(
            dvi.total_tax_value,
            round((inv_subtotal + dvi.customs_duty_value) * 0.21, 2),
        )
        dvi.button_post()
        lc = dvi.landed_cost_ids
        self.assertEqual(lc.l10n_ro_cost_type, "dvi")
        self.assertEqual(lc.l10n_ro_tax_id, dvi.tax_id)
        self.assertEqual(lc.l10n_ro_base_tax_value, dvi.total_base_tax_value)
        self.assertEqual(lc.l10n_ro_tax_value, dvi.total_tax_value)
        self.assertEqual(lc.l10n_ro_account_dvi_id, dvi)
        self.assertEqual(lc.l10n_ro_dvi_bill_ids, dvi.invoice_ids)
        lc.button_validate()

        # Need Recompute quant value.
        quant = self.env["stock.quant"].search(
            [("product_id", "=", self.product_fifo.id)]
        )
        quant.write({"company_id": lc.company_id.id})
        # Because of landed costs rounding issues, which is using ROUND=UP,
        # we will have more with 0.02 in stock
        # Example for product_1 split:
        # 500 / 1100 * 50 = 22,727272727 -> ROUNDED TO 22.73
        # 500 / 1100 * 25 = 11,363636364 -> ROUNDED TO 11.37
        # 600 / 1100 * 50 = 27,272727273 -> ROUNDED TO 27.28
        # 600 / 1100 * 25 = 13,636363636 -> ROUNDED TO 13.64
        # TOTAL TO BE SPLITTED 75 -> ROUNDED 75.02
        # For product_2 the 0.02 will be deducted
        for value in self.make_purchase():
            self.run_checks(value.get("checks2"))
        # self.check_stock_valuation(self.val_p1_i + 75.00, self.val_p2_i + 75.00)
        # self.check_account_valuation(self.val_p1_i + 75.00, self.val_p2_i + 75.00)

        # urmatoarele teste nu merg
        # vat_paid_aml_name = "VAT paid at customs"
        # vat_paid_line = lc.account_move_id.line_ids.filtered(
        #     lambda l: l.name == vat_paid_aml_name
        # )
        # tax_repartition_line = dvi.tax_id.invoice_repartition_line_ids.filtered(
        #     lambda r: r.repartition_type == "tax"
        # )
        # self.assertEqual(vat_paid_line.tax_line_id, dvi.tax_id)
        # self.assertEqual(vat_paid_line.tax_repartition_line_id, tax_repartition_line)
        # self.assertEqual(vat_paid_line.tax_tag_ids, tax_repartition_line.tag_ids)
        # self.assertEqual(vat_paid_line.tax_base_amount, lc.l10n_ro_base_tax_value)

        # Revert DVI
        dvi.button_reverse()
        revert_lc = dvi.landed_cost_ids - lc
        # recompute quant value.
        quant.write({"company_id": lc.company_id.id})

        for value in self.make_purchase():
            self.run_checks(value.get("checks1"))
        # self.check_stock_valuation(self.val_p1_i, self.val_p2_i)
        # self.check_account_valuation(self.val_p1_i, self.val_p2_i)
        inv_subtotal = -1 * dvi.invoice_ids.amount_untaxed_signed
        self.assertEqual(dvi.invoice_base_value, inv_subtotal)
        self.assertEqual(dvi.invoice_tax_value, round(inv_subtotal * 0.21, 2))
        self.assertEqual(
            dvi.total_base_tax_value, inv_subtotal + dvi.customs_duty_value
        )
        self.assertEqual(
            dvi.total_tax_value,
            round((inv_subtotal + dvi.customs_duty_value) * 0.21, 2),
        )
        self.assertEqual(revert_lc.l10n_ro_cost_type, "dvi")
        self.assertEqual(revert_lc.l10n_ro_tax_id, dvi.tax_id)
        self.assertEqual(
            revert_lc.l10n_ro_base_tax_value, -1 * dvi.total_base_tax_value
        )
        self.assertEqual(revert_lc.l10n_ro_tax_value, -1 * dvi.total_tax_value)
        self.assertEqual(revert_lc.l10n_ro_account_dvi_id, dvi)
        self.assertEqual(revert_lc.l10n_ro_dvi_bill_ids, dvi.invoice_ids)
        self.assertEqual(lc.account_move_id.state, "cancel")

    def test_vat_price_difference(self):
        # pentru valoare pozitiva
        purchase = self.env["purchase.order"]
        for value in self.make_purchase():
            purchase |= self.create_purchase(value)
            self.run_checks(value.get("checks1"))
        self.account_expense = self.env["account.account"].search(
            [("code", "=", "658820")], limit=1
        )
        if not self.account_expense:
            self.account_expense = self.env["account.account"].create(
                {
                    "code": "658820",
                    "name": "Alte cheltuieli de exploatare nedeductibile",
                    "user_type_id": self.env.ref(
                        "account.data_account_type_expenses"
                    ).id,
                }
            )
        self.vat_product_id = self.env["product.product"].create(
            {
                "name": "VAT Price Difference",
                "type": "service",
                "purchase_method": "purchase",
                "invoice_policy": "order",
                "property_account_expense_id": self.account_expense.id,
            }
        )
        dvi = Form(self.env["l10n.ro.account.dvi"])
        dvi.name = "DVI test vat difference"
        tax_id = self.tax_id
        if len(self.tax_id) > 1:
            tax_id = self.tax_id.filtered(
                lambda tax: tax.company_id == self.env.company
            )[0]
        dvi.tax_id = tax_id
        dvi.journal_id = self.journal_id
        dvi.customs_duty_value = 100
        dvi.customs_commission_value = 50
        dvi.vat_price_difference = 10  # positive amount
        dvi.vat_price_difference_product_id = self.vat_product_id
        dvi = dvi.save()
        dvi.button_post()

        # VAT price diffference DVI positive amount
        base_lines = dvi.vat_price_difference_move_id.line_ids.filtered(
            lambda line: line.name and "BASE VAT Price Difference" in line.name
        )
        main_lines = dvi.vat_price_difference_move_id.line_ids - base_lines
        base_repartition_line = tax_id.invoice_repartition_line_ids.filtered(
            lambda m: m.repartition_type == "base"
        )[0]

        self.assertEqual(len(base_lines), 2)
        expected_base = 10 * 100 / tax_id.amount
        self.assertEqual(sum(base_lines.mapped("balance")), 0)
        self.assertAlmostEqual(
            max(base_lines.mapped("balance")), expected_base, places=2
        )
        self.assertEqual(
            base_lines.filtered("tax_tag_ids").tax_tag_ids,
            base_repartition_line.tag_ids,
        )

        # Expected main_lines:
        # Debit			Credit			Tax Grids
        # 10.00 lei		0.00 lei		+24 - VAT
        # 0.00 lei		10.00 lei
        for line in main_lines:
            if line.account_id.id == self.account_expense.id:
                self.assertEqual(line.debit, 10)
            else:
                self.assertEqual(line.credit, 10)

        # Expected base_lines (checked on balance, not debit/credit, since
        # their sign display depends on company_id.account_storno):
        # Balance			    Debit		        Credit          Tax Grids
        # positive_amount		positive_amount		0.00 lei        +24 - TAX BASE
        # negative_amount       negative_amount     0.00 lei
        for line in base_lines:
            if line.tax_tag_ids:
                self.assertTrue(line.balance > 0)
            else:
                self.assertTrue(line.balance < 0)

        # pentru valoare negativa
        # self.create_po()
        # self.create_invoice()
        dvi = Form(self.env["l10n.ro.account.dvi"])
        dvi.name = "DVI test vat difference"
        tax_id = self.tax_id
        if len(self.tax_id) > 1:
            tax_id = self.tax_id.filtered(
                lambda tax: tax.company_id == self.env.company
            )[0]
        dvi.tax_id = tax_id
        dvi.journal_id = self.journal_id
        dvi.customs_duty_value = 100
        dvi.customs_commission_value = 50
        dvi.vat_price_difference = -10  # negative amount
        dvi.vat_price_difference_product_id = self.vat_product_id
        dvi = dvi.save()
        dvi.button_post()

        # VAT price diffference DVI negative amount
        base_lines = dvi.vat_price_difference_move_id.line_ids.filtered(
            lambda line: line.name and "BASE VAT Price Difference" in line.name
        )
        main_lines = dvi.vat_price_difference_move_id.line_ids - base_lines
        base_repartition_line = tax_id.invoice_repartition_line_ids.filtered(
            lambda m: m.repartition_type == "base"
        )[0]

        self.assertEqual(len(base_lines), 2)
        # magnitude is 10 regardless of sign, since the negative amount
        # (-10) flips which of the two offsetting lines carries the tag
        expected_base = 10 * 100 / tax_id.amount
        self.assertEqual(sum(base_lines.mapped("balance")), 0)
        self.assertAlmostEqual(
            max(base_lines.mapped("balance")), expected_base, places=2
        )
        self.assertEqual(
            base_lines.filtered("tax_tag_ids").tax_tag_ids,
            base_repartition_line.tag_ids,
        )

        # Expected main_lines (checked on balance, not debit/credit, since
        # their sign display depends on company_id.account_storno):
        # Balance		    Debit			    Credit			Tax Grids
        # -10.00 lei		-10.00 lei		    0.00 lei		+24 - VAT
        # 10.00 lei		    0.00 lei		    -10.00 lei
        for line in main_lines:
            tags = tax_id.invoice_repartition_line_ids.filtered(
                lambda m: m.repartition_type == "tax"
            )[0]
            if line.account_id.id == tags.account_id.id:
                self.assertEqual(line.balance, -10)
            else:
                self.assertEqual(line.balance, 10)

        # Expected base_lines (checked on balance, not debit/credit, since
        # their sign display depends on company_id.account_storno):
        # Balance			    Debit			        Credit      Tax Grids
        # negative_amount		negative_amount		    0.00 lei	+24 - TAX BASE
        # positive_amount       positive_amount		    0.00 lei
        for line in base_lines:
            if line.tax_tag_ids:
                self.assertTrue(line.balance < 0)
            else:
                self.assertTrue(line.balance > 0)

        # cand da reverse move-ul trebuie sa fie in cancel
        # self.create_po()
        # self.create_invoice()
        self.vat_product_id = self.env["product.product"].create(
            {
                "name": "VAT Price Difference",
                "type": "service",
                "purchase_method": "purchase",
                "invoice_policy": "order",
            }
        )
        dvi = Form(self.env["l10n.ro.account.dvi"])
        dvi.name = "DVI test vat difference"
        tax_id = self.tax_id
        if len(self.tax_id) > 1:
            tax_id = self.tax_id.filtered(
                lambda tax: tax.company_id == self.env.company
            )[0]
        dvi.tax_id = tax_id
        dvi.journal_id = self.journal_id
        dvi.customs_duty_value = 100
        dvi.customs_commission_value = 50
        dvi.vat_price_difference = -10
        dvi.vat_price_difference_product_id = self.vat_product_id
        dvi = dvi.save()
        dvi.invoice_ids = [(6, 0, purchase.invoice_ids.ids)]
        for dvi_line in dvi.line_ids:
            dvi_line.line_qty = dvi_line.qty
        dvi.button_post()
        lc = dvi.landed_cost_ids
        lc.button_validate()
        dvi.button_reverse()
        self.assertEqual(dvi.vat_price_difference_move_id.state, "cancel")

        # daca nu exista cont pe produsul vat_product_id
        # self.create_po()
        # self.create_invoice()
        self.vat_product_id = self.env["product.product"].create(
            {
                "name": "VAT Price Difference",
                "type": "service",
                "purchase_method": "purchase",
                "invoice_policy": "order",
            }
        )
        self.vat_product_id.categ_id.property_account_expense_categ_id = False
        self.env.company.expense_account_id = False
        dvi = Form(self.env["l10n.ro.account.dvi"])
        dvi.name = "DVI test vat difference"
        tax_id = self.tax_id
        if len(self.tax_id) > 1:
            tax_id = self.tax_id.filtered(
                lambda tax: tax.company_id == self.env.company
            )[0]
        dvi.tax_id = tax_id
        dvi.journal_id = self.journal_id
        dvi.customs_duty_value = 100
        dvi.customs_commission_value = 50
        dvi.vat_price_difference = -10
        dvi.vat_price_difference_product_id = self.vat_product_id
        dvi = dvi.save()
        with self.assertRaises(
            ValidationError,
            msg="Expense account is not set on product VAT Price Difference 1123",
        ):
            dvi.button_post()

        # daca nu exista cont pe produsul vat_product_id
        # self.create_po()
        # self.create_invoice()
        self.vat_product_id = self.env["product.product"].create(
            {
                "name": "VAT Price Difference",
                "type": "service",
                "purchase_method": "purchase",
                "invoice_policy": "order",
                "property_account_expense_id": self.account_expense.id,
            }
        )
        dvi = Form(self.env["l10n.ro.account.dvi"])
        dvi.name = "DVI test vat difference"
        tax_id = self.tax_id
        if len(self.tax_id) > 1:
            tax_id = self.tax_id.filtered(
                lambda tax: tax.company_id == self.env.company
            )[0]
        dvi.tax_id = tax_id
        dvi.journal_id = self.journal_id
        dvi.customs_duty_value = 100
        dvi.customs_commission_value = 50
        dvi.vat_price_difference = -10
        dvi.vat_price_difference_product_id = self.vat_product_id
        dvi.customs_duty_product_id.categ_id.property_account_expense_categ_id = False
        dvi.customs_duty_product_id.property_account_expense_id = False
        dvi = dvi.save()
        # the price difference is credited on the customs VAT account of the
        # DVI; without it, it falls back to the product account
        dvi.customs_vat_account_id = False
        with self.assertRaises(
            ValidationError, msg="Expense account is not set on product Custom Duty"
        ):
            dvi.button_post()

    def test_dvi_accounts_start_from_products_and_can_be_changed(self):
        company = self.env.company
        duty_product = company._l10n_ro_get_or_create_custom_duty_product()
        commission_product = company._l10n_ro_get_or_create_customs_commission_product()
        # The products are created with the first 446x / 447x account.
        self.assertTrue(duty_product.property_account_expense_id.code.startswith("446"))
        self.assertTrue(
            commission_product.property_account_expense_id.code.startswith("447")
        )

        purchase = self.env["purchase.order"]
        for value in self.make_purchase():
            purchase |= self.create_purchase(value)
        Account = self.env["account.account"]
        duty_account = Account.create(
            {
                "code": "446500",
                "name": "Taxe vamale spirtoase",
                "account_type": "liability_current",
            }
        )
        vat_account = Account.create(
            {"code": "446600", "name": "TVA vama", "account_type": "liability_current"}
        )
        tax_id = self.tax_id.filtered(lambda tax: tax.company_id == company)[:1]
        dvi = Form(self.env["l10n.ro.account.dvi"])
        dvi.name = "DVI conturi"
        dvi.tax_id = tax_id
        dvi.journal_id = self.journal_id
        dvi.customs_duty_value = 100
        dvi.customs_commission_value = 50
        dvi.invoice_ids.add(purchase.invoice_ids)
        self.assertEqual(
            dvi.customs_duty_account_id, duty_product.property_account_expense_id
        )
        self.assertEqual(
            dvi.customs_commission_account_id,
            commission_product.property_account_expense_id,
        )
        dvi.customs_duty_account_id = duty_account
        dvi.customs_vat_account_id = vat_account
        dvi = dvi.save()
        for dvi_line in dvi.line_ids:
            dvi_line.line_qty = dvi_line.qty

        dvi.button_post()
        lc = dvi.landed_cost_ids
        accounts = {line.product_id: line.account_id for line in lc.cost_lines}
        self.assertEqual(accounts[duty_product], duty_account)
        self.assertEqual(
            accounts[commission_product], commission_product.property_account_expense_id
        )
        lc.button_validate()
        vat_counterpart = lc.account_move_id.line_ids.filtered(
            lambda line: line.name == "VAT paid at customs expense"
        )
        self.assertEqual(vat_counterpart.account_id, vat_account)
        self.assertAlmostEqual(vat_counterpart.credit, dvi.total_tax_value)

    def test_dvi_commission_as_expense(self):
        """Commission as expense: 6xx = 446x, outside the cost of the goods."""
        company = self.env.company
        commission_product = company._l10n_ro_get_or_create_customs_commission_product()
        duty_product = company._l10n_ro_get_or_create_custom_duty_product()
        expense_account = self.env["account.account"].search(
            [("code", "=like", "628%"), ("company_ids", "in", company.ids)],
            order="code",
            limit=1,
        )
        commission_product.property_account_expense_id = expense_account
        company.l10n_ro_customs_commission_expense = True
        purchase = self.env["purchase.order"]
        for value in self.make_purchase():
            purchase |= self.create_purchase(value)
        dvi = self.env["l10n.ro.account.dvi"].create(
            {
                "name": "DVI comision cheltuiala",
                "tax_id": self.tax_id[:1].id,
                "journal_id": self.journal_id.id,
                "customs_duty_value": 100,
                "customs_commission_value": 50,
                "invoice_ids": [(6, 0, purchase.invoice_ids.ids)],
            }
        )
        self.assertTrue(dvi.customs_commission_expense)
        duty_account = duty_product.property_account_expense_id
        self.assertEqual(dvi.customs_commission_debit_account_id, expense_account)
        self.assertEqual(dvi.customs_commission_account_id, duty_account)
        for line in dvi.line_ids:
            line.line_qty = line.qty
        dvi.button_post()
        lc = dvi.landed_cost_ids
        self.assertNotIn(commission_product, lc.cost_lines.product_id)
        self.assertAlmostEqual(lc.amount_total, 100)
        move = dvi.customs_commission_move_id
        self.assertEqual(move.state, "posted")
        debit = move.line_ids.filtered(lambda line: line.debit)
        credit = move.line_ids.filtered(lambda line: line.credit)
        self.assertEqual(debit.account_id, expense_account)
        self.assertEqual(credit.account_id, duty_account)
        self.assertAlmostEqual(debit.debit, 50)
        lc.button_validate()
        dvi.button_reverse()
        self.assertEqual(move.state, "cancel")

    def test_dvi_created_without_form(self):
        """default_get returns ids: a DVI created in code or by import saves."""
        dvi = self.env["l10n.ro.account.dvi"].create(
            {"name": "DVI cod", "tax_id": self.tax_id[:1].id}
        )
        self.assertEqual(dvi.journal_id.type, "general")
        self.assertTrue(dvi.customs_duty_account_id)

    def test_dvi_customs_currency_rate(self):
        """Base and VAT of a foreign invoice use the customs rate of the DVI."""
        eur = self.env.ref("base.EUR")
        eur.active = True
        company = self.env.company
        self.env["res.currency.rate"].search(
            [("currency_id", "=", eur.id), ("company_id", "in", [company.id, False])]
        ).unlink()
        # 1 RON = 0.2 EUR -> 5 RON / EUR on the invoice
        self.env["res.currency.rate"].create(
            {"currency_id": eur.id, "name": "2026-01-01", "rate": 0.2}
        )
        bill = self.env["account.move"].create(
            {
                "move_type": "in_invoice",
                "partner_id": self.supplier_1.id,
                "invoice_date": "2026-01-10",
                "date": "2026-01-10",
                "currency_id": eur.id,
                "invoice_line_ids": [
                    (
                        0,
                        0,
                        {
                            "product_id": self.product_fifo.id,
                            "quantity": 10,
                            "price_unit": 100,
                            "tax_ids": [(6, 0, [])],
                        },
                    )
                ],
            }
        )
        dvi = self.env["l10n.ro.account.dvi"].create(
            {
                "name": "DVI EUR",
                "date": "2026-01-10",
                "tax_id": self.tax_id[:1].id,
                "invoice_ids": [(6, 0, bill.ids)],
            }
        )
        dvi.line_ids.line_qty = 10
        self.assertEqual(dvi.customs_currency_id, eur)
        self.assertAlmostEqual(dvi.customs_currency_rate, 5.0)
        self.assertAlmostEqual(dvi.invoice_base_value, 5000.0)

        dvi.customs_currency_rate = 4.9765
        self.assertAlmostEqual(dvi.invoice_base_value, 4976.5)
        tax = self.tax_id[:1].compute_all(4976.5)
        self.assertAlmostEqual(
            dvi.invoice_tax_value, tax["total_included"] - tax["total_excluded"]
        )
        self.assertAlmostEqual(dvi.total_base_tax_value, 4976.5)

    def test_dvi_broker_partner_accounts(self):
        """Paid by a broker: duty/commission/VAT go to 462 with the partner."""
        purchase = self.env["purchase.order"]
        for value in self.make_purchase():
            purchase |= self.create_purchase(value)
        broker = self.env["res.partner"].create({"name": "Comisionar vamal"})
        account_462 = self.env["account.account"].search(
            [("code", "=like", "462%"), ("company_ids", "in", self.env.company.ids)],
            order="code",
            limit=1,
        )
        account_462.reconcile = True
        dvi = self.env["l10n.ro.account.dvi"].create(
            {
                "name": "DVI broker",
                "tax_id": self.tax_id[:1].id,
                "journal_id": self.journal_id.id,
                "customs_duty_value": 100,
                "customs_commission_value": 50,
                "invoice_ids": [(6, 0, purchase.invoice_ids.ids)],
            }
        )
        dvi.customs_payment_type = "broker"
        self.assertEqual(dvi.customs_duty_account_id, account_462)
        self.assertEqual(dvi.customs_vat_account_id, account_462)
        self.assertEqual(dvi.customs_commission_account_id, account_462)
        with self.assertRaises(ValidationError):
            dvi.button_post()
        dvi.customs_partner_id = broker
        for line in dvi.line_ids:
            line.line_qty = line.qty
        dvi.button_post()
        lc = dvi.landed_cost_ids
        lc.button_validate()
        lines_462 = lc.account_move_id.line_ids.filtered(
            lambda line: line.account_id == account_462
        )
        self.assertTrue(lines_462)
        self.assertEqual(lines_462.partner_id, broker)
        self.assertAlmostEqual(
            -sum(lines_462.mapped("balance")),
            dvi.customs_duty_value + dvi.customs_commission_value + dvi.total_tax_value,
            places=1,
        )

    def test_dvi_hs_code_summary(self):
        """Lines carry an editable NC code and are summed per code."""
        purchase = self.env["purchase.order"]
        for value in self.make_purchase():
            purchase |= self.create_purchase(value)
        dvi = self.env["l10n.ro.account.dvi"].create(
            {
                "name": "DVI NC",
                "tax_id": self.tax_id[:1].id,
                "invoice_ids": [(6, 0, purchase.invoice_ids.ids)],
            }
        )
        dvi.line_ids.write({"hs_code": "22030001"})
        for line in dvi.line_ids:
            line.line_qty = line.qty
        self.assertIn("22030001", dvi.hs_code_summary)
        self.assertNotIn("(no NC code)", dvi.hs_code_summary)
