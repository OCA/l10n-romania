# Copyright (C) 2022 NextERP Romania
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html)


import logging

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

_logger = logging.getLogger(__name__)


class AccountInvoiceDVI(models.Model):
    _name = "l10n.ro.account.dvi"
    _inherit = "mail.thread"  # pentru tracking pe state
    _description = "Create DVI for invoices"

    name = fields.Char(required=True)
    date = fields.Date(required=True)

    state = fields.Selection(
        string="Status",
        selection=[("draft", "Draft"), ("posted", "Posted"), ("reversed", "Reversed")],
        copy=False,
        index=True,
        readonly=True,
        tracking=True,
        default="draft",
    )
    company_id = fields.Many2one(
        "res.company",
        required=True,
        readonly=True,
        default=lambda self: self.env.company,
    )

    journal_id = fields.Many2one(
        "account.journal",
        string="Journal",
        required=True,
        domain="[('type', '=', 'general'), ('company_id', '=', company_id)]",
    )
    currency_id = fields.Many2one(
        related="company_id.currency_id",
        readonly=True,
        store=True,
        help="Utility field to express amount currency",
    )
    tax_id = fields.Many2one(
        "account.tax",
        required=True,
        domain="[('type_tax_use', '=', 'purchase'), ('company_id', '=', company_id)]",
        help="Is the vat that is paid in custom for products."
        " default is taken from custom duty tax"
        ". will put this vat tag in journal entry to find it in reports",
    )
    line_ids = fields.One2many(
        "l10n.ro.account.dvi.line",
        "dvi_id",
        string="DVI Lines",
        copy=False,
    )
    total_base_tax_value = fields.Monetary(
        compute="_compute_total_tax_value",
        readonly=True,
        help="Is readonly sum of product tax and custom tax."
        "This must be the tax value that you have on dvi",
    )
    total_tax_value = fields.Monetary(
        compute="_compute_total_tax_value",
        readonly=True,
        help="Is readonly sum of product tax and custom tax."
        "This must be the tax value that you have on dvi",
    )

    customs_duty_product_id = fields.Many2one(
        "product.product",
        required=True,
        help="A product type service with l10n_ro_custom_duty checked"
        " (purchase tab).  Journal entry for duty will be with this product &"
        " default vat for custom duty and invoice - to find it in declaration"
        " based on tags",
    )
    customs_duty_value = fields.Monetary(help="This is a value from received dvi")
    customs_duty_tax_value = fields.Monetary(
        readonly=True,
        compute="_compute_total_tax_value",
        help="readonly computed tax from custom_duty_value",
    )

    customs_commission_product_id = fields.Many2one(
        "product.product",
        required=True,
        help="Product type service with l10n_ro_custom_commission checed "
        "(in purchase tab). Journal entry for commission will be with this product",
    )
    customs_commission_value = fields.Monetary(help="taken from dvi if exists")
    customs_commission_expense = fields.Boolean(
        string="Commission as Expense",
        default=lambda self: self.env.company.l10n_ro_customs_commission_expense,
        help="Book the commission as an expense (debit the expense account of "
        "the commission product, credit the customs authority) instead of "
        "adding it to the cost of the goods.",
    )
    customs_commission_debit_account_id = fields.Many2one(
        "account.account",
        string="Commission Expense Account",
        compute="_compute_customs_commission_debit_account_id",
        store=True,
        readonly=False,
        check_company=True,
        help="Expense account debited with the commission when it is booked "
        "as an expense. Starts from the expense account of the commission "
        "product.",
    )
    customs_commission_move_id = fields.Many2one(
        "account.move",
        readonly=True,
        copy=False,
        help="Entry of the commission booked as an expense",
    )

    customs_payment_type = fields.Selection(
        [
            ("direct", "Company pays customs"),
            ("broker", "Customs broker pays on behalf of the company"),
        ],
        string="Customs Paid By",
        required=True,
        default="direct",
        help="Direct: duty, commission and VAT are owed to the customs "
        "authority (446x/447x). Broker: a customs broker pays them in the name "
        "of the company and invoices them back, so they are owed to the broker "
        "(462) and reconciled with the payment made to the broker.",
    )
    customs_partner_id = fields.Many2one(
        "res.partner",
        string="Customs Partner",
        check_company=True,
        help="Customs authority or customs broker. It is set on the credit "
        "lines of duty, commission and VAT, so they can be reconciled with "
        "the bank payment.",
    )
    customs_vat_debit_account_id = fields.Many2one(
        "account.account",
        string="VAT Debit Account",
        compute="_compute_customs_vat_debit_account_id",
        help="Deductible VAT account, taken from the DVI tax.",
    )

    # The accounts start from the products and can be changed on each DVI:
    # the same customs office books duty, commission and VAT on different
    # 446x/447x analytics depending on the goods (spirits, tobacco, ...).
    customs_duty_account_id = fields.Many2one(
        "account.account",
        compute="_compute_customs_accounts",
        store=True,
        readonly=False,
        check_company=True,
        help="Account credited with the customs duty (usually 446x). "
        "Starts from the expense account of the customs duty product.",
    )
    customs_commission_account_id = fields.Many2one(
        "account.account",
        compute="_compute_customs_accounts",
        store=True,
        readonly=False,
        check_company=True,
        help="Account credited with the customs commission (usually 447x). "
        "Starts from the expense account of the customs commission product.",
    )
    customs_vat_account_id = fields.Many2one(
        "account.account",
        compute="_compute_customs_accounts",
        store=True,
        readonly=False,
        check_company=True,
        help="Account credited with the VAT paid at customs, against the "
        "deductible VAT (usually 446x). Starts from the customs duty account.",
    )

    invoice_ids = fields.Many2many(
        "account.move",
        string="Invoices",
        required=True,
        domain=[("move_type", "in", ["in_invoice", "in_refund"])],
    )
    customs_currency_id = fields.Many2one(
        "res.currency",
        compute="_compute_customs_currency_id",
        store=True,
        readonly=False,
        help="Currency of the invoices declared in customs. "
        "Starts from the currency of the selected invoices.",
    )
    is_foreign_currency = fields.Boolean(compute="_compute_is_foreign_currency")
    customs_currency_rate = fields.Float(
        string="Customs Exchange Rate",
        digits=(12, 6),
        compute="_compute_customs_currency_rate",
        store=True,
        readonly=False,
        help="Exchange rate used by customs (company currency for one unit of "
        "the customs currency), as written on the DVI. The base and VAT of "
        "the invoice lines are computed with this rate instead of the rate of "
        "the invoices, so they match the amounts on the DVI.",
    )
    invoice_base_value = fields.Monetary(
        compute="_compute_amount", help="Invoices value without taxes"
    )
    invoice_tax_value = fields.Monetary(
        compute="_compute_amount",
        help="default is computed as tax_id from product;"
        " is not recomputed based on selected vat",
    )

    hs_code_summary = fields.Html(
        string="Summary by NC Code",
        compute="_compute_hs_code_summary",
        sanitize=False,
        help="DVI lines grouped by NC (HS) code, to check against the DVI.",
    )

    landed_cost_ids = fields.One2many(
        "stock.landed.cost", "l10n_ro_account_dvi_id", readonly=True
    )
    vat_price_difference = fields.Monetary(
        help="VAT price difference",
    )
    vat_price_difference_product_id = fields.Many2one(
        "product.product", help="Product for vat price difference"
    )
    vat_price_difference_move_id = fields.Many2one(
        "account.move", readonly=True, help="Move for vat price difference"
    )

    @api.depends("tax_id")
    def _compute_customs_vat_debit_account_id(self):
        for dvi in self:
            dvi.customs_vat_debit_account_id = (
                dvi.tax_id.invoice_repartition_line_ids.filtered(
                    lambda r: r.repartition_type == "tax"
                )[:1].account_id
            )

    def _get_customs_broker_account(self):
        self.ensure_one()
        return self.env["account.account"].search(
            [
                ("code", "=like", "462%"),
                ("company_ids", "in", self.company_id.ids),
                ("active", "=", True),
            ],
            order="code",
            limit=1,
        )

    @api.depends("customs_commission_product_id")
    def _compute_customs_commission_debit_account_id(self):
        for dvi in self:
            commission = dvi.customs_commission_product_id.product_tmpl_id
            dvi.customs_commission_debit_account_id = (
                commission.get_product_accounts()["expense"] if commission else False
            )

    @api.depends(
        "customs_duty_product_id",
        "customs_commission_product_id",
        "customs_payment_type",
        "customs_commission_expense",
    )
    def _compute_customs_accounts(self):
        for dvi in self:
            if dvi.customs_payment_type == "broker":
                account = dvi._get_customs_broker_account()
                dvi.customs_duty_account_id = account
                dvi.customs_vat_account_id = account
                dvi.customs_commission_account_id = account
                continue
            duty = dvi.customs_duty_product_id.product_tmpl_id
            commission = dvi.customs_commission_product_id.product_tmpl_id
            duty_account = duty.get_product_accounts()["expense"] if duty else False
            dvi.customs_duty_account_id = duty_account
            dvi.customs_vat_account_id = duty_account
            if dvi.customs_commission_expense:
                # The product account is the expense: the commission is owed
                # to the customs authority, like the duty.
                dvi.customs_commission_account_id = duty_account
            else:
                dvi.customs_commission_account_id = (
                    commission.get_product_accounts()["expense"]
                    if commission
                    else False
                )

    @api.depends("invoice_ids.currency_id", "company_id")
    def _compute_customs_currency_id(self):
        for dvi in self:
            currencies = dvi.invoice_ids.currency_id
            if dvi.invoice_ids:
                dvi.customs_currency_id = (
                    currencies[:1] if len(currencies) == 1 else False
                )
            elif not dvi.customs_currency_id:
                dvi.customs_currency_id = dvi.company_id.currency_id

    @api.depends("customs_currency_id", "company_id")
    def _compute_is_foreign_currency(self):
        for dvi in self:
            dvi.is_foreign_currency = bool(
                dvi.customs_currency_id
                and dvi.customs_currency_id != dvi.company_id.currency_id
            )

    @api.depends("customs_currency_id", "date", "company_id")
    def _compute_customs_currency_rate(self):
        for dvi in self:
            currency = dvi.customs_currency_id
            company_currency = dvi.company_id.currency_id
            if not currency or currency == company_currency:
                dvi.customs_currency_rate = 1.0
                continue
            dvi.customs_currency_rate = currency._get_conversion_rate(
                currency,
                company_currency,
                dvi.company_id,
                dvi.date or fields.Date.context_today(dvi),
            )

    @api.model
    def default_get(self, fields_list):
        defaults = super().default_get(fields_list)
        defaults["date"] = fields.Date.today()
        if "company_id" not in defaults:
            defaults["company_id"] = self.env.company.id
        domain = [
            ("type", "=", "general"),
            ("company_id", "=", self.env.company.id),
        ]
        defaults["journal_id"] = (
            self.env["account.journal"].search(domain, limit=1).id or False
        )
        customs_duty_product = (
            self.env.company._l10n_ro_get_or_create_custom_duty_product()
        )
        vat_price_difference_product = (
            self.env.company._l10n_ro_get_or_create_vat_price_difference_product()
        )
        customs_commission_product = (
            self.env.company._l10n_ro_get_or_create_customs_commission_product()
        )
        defaults["customs_duty_product_id"] = customs_duty_product.id
        defaults["customs_commission_product_id"] = customs_commission_product.id
        defaults["vat_price_difference_product_id"] = vat_price_difference_product.id
        return defaults

    def action_view_landed_costs(self):
        self.ensure_one()
        if not self.landed_cost_ids:
            raise ValidationError(
                self.env._("You do not have created landed costs for this DVI")
            )
        action = self.env.ref("stock_landed_costs.action_stock_landed_cost")
        action = action.sudo().read()[0]
        action["domain"] = [("id", "in", self.landed_cost_ids.ids)]
        return action

    @api.depends(
        "invoice_base_value", "invoice_tax_value", "tax_id", "customs_duty_value"
    )
    def _compute_total_tax_value(self):
        for rec in self:
            if rec.customs_duty_value and rec.tax_id:
                tax_values = rec.tax_id.compute_all(rec.customs_duty_value)
                rec.customs_duty_tax_value = (
                    tax_values["total_included"] - tax_values["total_excluded"]
                )
            else:
                rec.customs_duty_tax_value = 0
            rec.total_base_tax_value = rec.invoice_base_value + rec.customs_duty_value
            rec.total_tax_value = rec.invoice_tax_value + rec.customs_duty_tax_value

    @api.depends(
        "line_ids.hs_code",
        "line_ids.line_qty",
        "line_ids.base_amount",
        "line_ids.vat_amount",
    )
    def _compute_hs_code_summary(self):
        for dvi in self:
            groups = {}
            for line in dvi.line_ids:
                group = groups.setdefault(line.hs_code or "", [0.0, 0.0, 0.0, 0])
                group[0] += line.line_qty
                group[1] += line.base_amount
                group[2] += line.vat_amount
                group[3] += 1
            if not groups:
                dvi.hs_code_summary = False
                continue
            cur = dvi.currency_id

            def money(value, cur=cur):
                return f"{cur.round(value):,.2f}"

            cell = Markup("<td class='text-end'>%s</td>")
            rows = Markup("").join(
                Markup("<tr><td>%s</td>%s%s%s%s</tr>")
                % (
                    code or dvi.env._("(no NC code)"),
                    cell % count,
                    cell % f"{qty:,.2f}",
                    cell % money(base),
                    cell % money(vat),
                )
                for code, (qty, base, vat, count) in sorted(groups.items())
            )
            total = [sum(g[i] for g in groups.values()) for i in range(4)]
            head = Markup("<th class='text-end'>%s</th>")
            dvi.hs_code_summary = Markup(
                "<table class='table table-sm o_list_table'><thead><tr>"
                "<th>%s</th>%s%s%s%s</tr></thead><tbody>%s</tbody>"
                "<tfoot><tr class='fw-bold'><td>%s</td>%s%s%s%s</tr></tfoot>"
                "</table>"
            ) % (
                dvi.env._("NC Code"),
                head % dvi.env._("Lines"),
                head % dvi.env._("DVI Quantity"),
                head % dvi.env._("Base"),
                head % dvi.env._("VAT"),
                rows,
                dvi.env._("Total"),
                cell % total[3],
                cell % f"{total[0]:,.2f}",
                cell % money(total[1]),
                cell % money(total[2]),
            )

    @api.depends(
        "line_ids.base_amount",
        "line_ids.vat_amount",
        "customs_currency_rate",
        "customs_currency_id",
    )
    def _compute_amount(self):
        for dvi in self:
            dvi.invoice_base_value = sum(line.base_amount for line in dvi.line_ids)
            dvi.invoice_tax_value = sum(line.vat_amount for line in dvi.line_ids)

    def write(self, vals):
        res = super().write(vals)
        if vals.get("invoice_ids"):
            for dvi in self:
                new_lines = []
                if dvi.line_ids:
                    dvi.line_ids.unlink()
                for invoice in dvi.invoice_ids:
                    invoice_lines = invoice.invoice_line_ids.filtered(
                        lambda line: (
                            line.display_type not in ("line_section", "line_note")
                            and (
                                line.product_id.type == "consu"
                                or line.is_landed_costs_line is True
                            )
                        )
                    )
                    for inv_line in invoice_lines:
                        new_lines.append(
                            (
                                0,
                                0,
                                {
                                    "dvi_id": dvi.id,
                                    "invoice_id": invoice.id,
                                    "invoice_line_id": inv_line.id,
                                },
                            )
                        )
                dvi.line_ids = new_lines
        return res

    def create_account_move_dvi(self):
        account1 = (
            self.vat_price_difference_product_id.product_tmpl_id.get_product_accounts()[
                "expense"
            ].id
        )
        account2 = (
            self.customs_vat_account_id
            or self.customs_duty_product_id.product_tmpl_id.get_product_accounts()[
                "expense"
            ]
        ).id
        vals = {}
        msg = "Expense account is not set on product %s."
        if not account1:
            raise ValidationError(
                (self.env._(msg), self.vat_price_difference_product_id.name)
            )
        if not account2:
            raise ValidationError((self.env._(msg), self.customs_duty_product_id.name))
        if account1 and account2:
            amount = self.vat_price_difference
            # Always use invoice_repartition_line_ids, even when amount < 0:
            # the negative balance already nets out correctly in the tax
            # grid, so there's no need to switch to refund_repartition_line_ids.
            tags = self.tax_id.invoice_repartition_line_ids.filtered(
                lambda m: m.repartition_type == "tax"
            )[0]
            base_repartition_line = self.tax_id.invoice_repartition_line_ids.filtered(
                lambda m: m.repartition_type == "base"
            )[0]
            if self.company_id.account_cash_basis_base_account_id:
                base_account_id = self.company_id.account_cash_basis_base_account_id.id
            else:
                base_account_id = tags.account_id.id

            base_value = self.tax_id._l10n_ro_get_base_from_tax_amount(
                amount, currency=self.company_id.currency_id
            )
            vals = {
                "ref": "VAT Price Difference " + self.name,
                "journal_id": self.journal_id.id,
                "move_type": "entry",
                "date": self.date,
                "line_ids": [
                    (
                        0,
                        0,
                        {
                            "account_id": account1
                            if amount > 0
                            else tags.account_id.id,
                            "currency_id": self.currency_id.id,
                            "debit": amount,
                            "credit": 0.0,
                            "amount_currency": amount,
                            "balance": amount,
                            "tax_tag_ids": tags.tag_ids,
                        },
                    ),
                    (
                        0,
                        0,
                        {
                            "account_id": account2,
                            "partner_id": self.customs_partner_id.id,
                            "currency_id": self.currency_id.id,
                            "debit": 0.0,
                            "credit": amount,
                            "amount_currency": -amount,
                            "balance": -amount,
                        },
                    ),
                    (
                        0,
                        0,
                        {
                            "name": self.env._("BASE VAT Price Difference"),
                            "account_id": base_account_id,
                            "currency_id": self.currency_id.id,
                            "debit": base_value,
                            "credit": 0.0,
                            "amount_currency": base_value,
                            "balance": base_value,
                            "tax_base_amount": base_value,
                            "tax_tag_ids": base_repartition_line.tag_ids,
                        },
                    ),
                    (
                        0,
                        0,
                        {
                            "name": self.env._("BASE VAT Price Difference - offset"),
                            "account_id": base_account_id,
                            "currency_id": self.currency_id.id,
                            "debit": -base_value,
                            "credit": 0.0,
                            "amount_currency": -base_value,
                            "balance": -base_value,
                        },
                    ),
                ],
            }
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        dvis = super().create(vals_list)
        for vals in vals_list:
            if vals.get("invoice_ids"):
                for dvi in dvis:
                    new_lines = []
                    if dvi.line_ids:
                        dvi.line_ids.unlink()
                    for invoice in dvi.invoice_ids:
                        invoice_lines = invoice.invoice_line_ids.filtered(
                            lambda line: (
                                line.display_type not in ("line_section", "line_note")
                                and (
                                    line.product_id.type == "consu"
                                    or line.is_landed_costs_line is True
                                )
                            )
                        )
                        for inv_line in invoice_lines:
                            new_lines.append(
                                (
                                    0,
                                    0,
                                    {
                                        "dvi_id": dvi.id,
                                        "invoice_id": invoice.id,
                                        "invoice_line_id": inv_line.id,
                                    },
                                )
                            )
                    dvi.line_ids = new_lines
        return dvis

    def button_post(self):
        self.ensure_one()
        if self.state != "draft":
            raise ValidationError(
                self.env._("You can only post DVI from 'draft' state.")
            )

        self._check_customs_partner()
        values = self.prepare_dvi_landed_cost_values()
        landed_cost = self.env["stock.landed.cost"].create(values)
        action = self.env.ref("stock_landed_costs.action_stock_landed_cost")
        action = action.read()[0]

        if self.vat_price_difference_product_id and self.vat_price_difference != 0:
            values_move = self.create_account_move_dvi()
            move = self.env["account.move"].create(values_move)

            move.action_post()
            self.vat_price_difference_move_id = move.id

        if self.customs_commission_expense and self.customs_commission_value:
            move = self.env["account.move"].create(
                self._prepare_commission_expense_move()
            )
            move.action_post()
            self.customs_commission_move_id = move

        action["views"] = [(False, "form")]
        action["res_id"] = landed_cost.id
        self.state = "posted"
        return action

    def _prepare_commission_expense_move(self):
        self.ensure_one()
        debit = self.customs_commission_debit_account_id
        credit = self.customs_commission_account_id
        if not debit or not credit:
            raise ValidationError(
                self.env._(
                    "Set the commission expense and credit accounts on DVI %s.",
                    self.name,
                )
            )
        name = self.env._("Customs commission %s", self.name)
        amount = self.customs_commission_value
        return {
            "ref": name,
            "journal_id": self.journal_id.id,
            "move_type": "entry",
            "date": self.date,
            "line_ids": [
                (
                    0,
                    0,
                    {
                        "name": name,
                        "account_id": debit.id,
                        "debit": amount,
                        "credit": 0.0,
                    },
                ),
                (
                    0,
                    0,
                    {
                        "name": name,
                        "account_id": credit.id,
                        "partner_id": self.customs_partner_id.id,
                        "debit": 0.0,
                        "credit": amount,
                    },
                ),
            ],
        }

    def _get_customs_credit_accounts(self):
        self.ensure_one()
        return (
            self.customs_duty_account_id
            | self.customs_commission_account_id
            | self.customs_vat_account_id
        )

    def _check_customs_partner(self):
        self.ensure_one()
        if self.customs_payment_type != "broker":
            return
        if not self.customs_partner_id:
            raise ValidationError(
                self.env._("Set the customs broker on DVI %s.", self.name)
            )
        not_reconcilable = self._get_customs_credit_accounts().filtered(
            lambda a: not a.reconcile
        )
        if not_reconcilable:
            raise ValidationError(
                self.env._(
                    "The accounts owed to the customs broker must allow "
                    "reconciliation: %s",
                    ", ".join(not_reconcilable.mapped("display_name")),
                )
            )

    def button_reverse(self):
        self.ensure_one()
        if self.state != "posted":
            raise UserError(self.env._("Only Posted DVI can be reversed."))
        for lc in self.landed_cost_ids:
            if lc.account_move_id:
                if lc.account_move_id.state == "posted":
                    lc.account_move_id.button_draft()
                if lc.account_move_id.state == "draft":
                    lc.account_move_id.button_cancel()

        values = self.prepare_dvi_landed_cost_values()
        values["l10n_ro_base_tax_value"] = -1 * values["l10n_ro_base_tax_value"]
        values["l10n_ro_tax_value"] = -1 * values["l10n_ro_tax_value"]
        for line in values.get("cost_lines"):
            line_vals = line[2]
            line_vals["price_unit"] = -1 * line_vals["price_unit"]
        landed_cost = self.env["stock.landed.cost"].create(values)
        landed_cost.with_context(l10n_ro_revert_landed_cost=True).button_validate()
        action = self.env.ref("stock_landed_costs.action_stock_landed_cost")
        action = action.read()[0]

        action["views"] = [(False, "form")]
        action["res_id"] = landed_cost.id
        if self.vat_price_difference_move_id:
            if self.vat_price_difference_move_id.state == "posted":
                self.vat_price_difference_move_id.button_draft()
            if self.vat_price_difference_move_id.state == "draft":
                self.vat_price_difference_move_id.button_cancel()
        if self.customs_commission_move_id:
            if self.customs_commission_move_id.state == "posted":
                self.customs_commission_move_id.button_draft()
            if self.customs_commission_move_id.state == "draft":
                self.customs_commission_move_id.button_cancel()

        self.state = "reversed"
        return action

    def prepare_dvi_landed_cost_values(self):
        values = self.prepare_dvi_landed_cost_vals()
        if self.customs_duty_value:
            product = self.customs_duty_product_id
            accounts_data = dict(product.product_tmpl_id.get_product_accounts())
            if self.customs_duty_account_id:
                accounts_data["expense"] = self.customs_duty_account_id
            values["cost_lines"] += self.prepare_dvi_landed_cost_lines(
                product, self.customs_duty_value, accounts_data
            )

        if self.customs_commission_value and not self.customs_commission_expense:
            product = self.customs_commission_product_id
            accounts_data = dict(product.product_tmpl_id.get_product_accounts())
            if self.customs_commission_account_id:
                accounts_data["expense"] = self.customs_commission_account_id
            values["cost_lines"] += self.prepare_dvi_landed_cost_lines(
                product, self.customs_commission_value, accounts_data
            )
        return values

    def prepare_dvi_landed_cost_vals(self):
        pickings = self.env["stock.picking"]

        for line in self.line_ids:
            pickings |= (
                line.invoice_line_id.purchase_line_id.order_id.picking_ids.filtered(
                    lambda p: p.state == "done"
                )
            )
        return {
            "date": self.date,
            "l10n_ro_cost_type": "dvi",
            "picking_ids": [(6, 0, pickings.ids)],
            "cost_lines": [],
            "account_journal_id": self.journal_id.id,
            "l10n_ro_tax_id": self.tax_id.id,
            "l10n_ro_base_tax_value": self.total_base_tax_value,
            "l10n_ro_tax_value": self.total_tax_value,
            "l10n_ro_account_dvi_id": self.id,
            "l10n_ro_dvi_bill_ids": self.invoice_ids,
        }

    def prepare_dvi_landed_cost_lines(self, product, value, accounts_data):
        return [
            (
                0,
                0,
                {
                    "name": product.name,
                    "product_id": product.id,
                    "price_unit": value,
                    "split_method": "by_current_cost_price",
                    "account_id": accounts_data["expense"].id,
                },
            )
        ]


class AccountDVILine(models.Model):
    _name = "l10n.ro.account.dvi.line"
    _description = "DVI Lines"

    dvi_id = fields.Many2one(
        "l10n.ro.account.dvi",
        string="DVI Ref",
        ondelete="cascade",
        required=True,
        index=True,
    )
    company_id = fields.Many2one(
        "res.company", string="Company", related="dvi_id.company_id", store=True
    )
    currency_id = fields.Many2one("res.currency", related="dvi_id.currency_id")
    tax_id = fields.Many2one("account.tax", related="dvi_id.tax_id")
    invoice_id = fields.Many2one(
        "account.move",
        string="DVI Invoice",
        copy=False,
        readonly=True,
        check_company=True,
        index=True,
    )
    invoice_line_id = fields.Many2one(
        "account.move.line",
        "Invoice Line",
        copy=False,
        readonly=True,
        check_company=True,
    )
    name = fields.Char(related="invoice_line_id.name", readonly=True)
    product_id = fields.Many2one(related="invoice_line_id.product_id", readonly=True)
    product_uom_id = fields.Many2one(
        related="invoice_line_id.product_uom_id", readonly=True
    )
    price_unit = fields.Float(related="invoice_line_id.price_unit", readonly=True)
    qty = fields.Float(related="invoice_line_id.quantity", readonly=True)
    price_subtotal = fields.Monetary(related="invoice_line_id.balance", readonly=True)
    hs_code = fields.Char(
        string="NC Code",
        compute="_compute_hs_code",
        store=True,
        readonly=False,
        help="Combined Nomenclature (HS / Intrastat) code declared in customs. "
        "Starts from the product.",
    )
    line_qty = fields.Float(
        string="DVI Quantity",
        default=1.0,
        digits="Product Unit of Measure",
        help="The quantity declared in the DVI.",
    )
    base_amount = fields.Float(compute="_compute_base_vat_amount")
    vat_amount = fields.Float(string="VAT Amount", compute="_compute_base_vat_amount")

    @api.depends("invoice_line_id.product_id")
    def _compute_hs_code(self):
        for line in self:
            tmpl = line.invoice_line_id.product_id.product_tmpl_id
            code = False
            if "intrastat_code_id" in tmpl._fields and tmpl.intrastat_code_id:
                code = tmpl.intrastat_code_id.code
            if not code and "hs_code" in tmpl._fields:
                code = tmpl.hs_code
            line.hs_code = code or line.hs_code

    @api.depends(
        "line_qty",
        "invoice_line_id.balance",
        "invoice_line_id.amount_currency",
        "dvi_id.tax_id",
        "dvi_id.customs_currency_id",
        "dvi_id.customs_currency_rate",
    )
    def _compute_base_vat_amount(self):
        for line in self:
            base_amount = vat_amount = 0
            if line.qty:
                base_amount = line.line_qty / line.qty * line._get_customs_amount()
                if line.currency_id:
                    base_amount = line.currency_id.round(base_amount)
                tax_values = line.dvi_id.tax_id.compute_all(base_amount)
                vat_amount = tax_values["total_included"] - tax_values["total_excluded"]
            line.base_amount = base_amount
            line.vat_amount = vat_amount

    def _get_customs_amount(self):
        """Line value in company currency at the customs exchange rate.

        A foreign currency invoice is converted with the rate written on the
        DVI, not with the rate of the invoice, otherwise the base and the VAT
        differ from the DVI amounts.
        """
        self.ensure_one()
        inv_line = self.invoice_line_id
        dvi = self.dvi_id
        if (
            dvi.customs_currency_rate
            and inv_line.currency_id
            and inv_line.currency_id == dvi.customs_currency_id
            and inv_line.currency_id != inv_line.company_currency_id
        ):
            return inv_line.amount_currency * dvi.customs_currency_rate
        return inv_line.balance
