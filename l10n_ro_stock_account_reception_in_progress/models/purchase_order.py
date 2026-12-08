# Copyright (C) 2022 NextERP Romania
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import groupby


class PurchaseOrder(models.Model):
    _name = "purchase.order"
    _inherit = ["purchase.order", "l10n.ro.mixin"]

    l10n_ro_reception_in_progress = fields.Boolean(
        string="Romania - Reception in progress"
    )

    l10n_ro_can_create_reception_in_progress_invoice = fields.Boolean(
        compute="_compute_l10n_ro_can_create_reception_in_progress_invoice",
        string="Romania - Can create Reception in Progress bill",
    )

    @api.depends(
        "state",
        "order_line.product_qty",
        "order_line.qty_received",
        "order_line.qty_invoiced",
        "order_line.display_type",
    )
    def _compute_l10n_ro_can_create_reception_in_progress_invoice(self):
        for order in self:
            lines = order.order_line.filtered(
                lambda line: not line.display_type and line.product_id
            )
            order.l10n_ro_can_create_reception_in_progress_invoice = (
                order.state == "purchase"
                and any(
                    line.product_uom_id.compare(line.qty_received, line.product_qty) < 0
                    for line in lines
                )
                and any(
                    line._l10n_ro_reception_in_progress_qty_to_invoice() > 0
                    for line in lines
                )
            )

    def action_create_reception_in_progress_invoice(self):
        """Create the reception in progress invoice associated to the PO."""
        self = self.with_context(
            l10n_ro_reception_in_progress=True, valued_type="reception_in_progress"
        )
        # Flag the order and its receipts before creating the invoice so that the
        # invoice lines (account_id is computed at creation time) and the stock
        # moves use the reception in progress account (e.g. 327) instead of the
        # standard stock valuation account.
        self.l10n_ro_reception_in_progress = True
        self.picking_ids.l10n_ro_reception_in_progress = True
        # 1) Prepare invoice vals and clean-up the section lines
        invoice_vals_list = []
        sequence = 10
        for order in self:
            order = order.with_company(order.company_id)
            pending_section = None
            # Invoice values.
            invoice_vals = order._prepare_invoice()
            # Invoice line values (keep only necessary sections).
            for line in order.order_line:
                if line.display_type in ("line_section", "line_subsection"):
                    pending_section = line
                    continue
                if line.display_type:
                    continue
                # Bill only what was not billed yet (posted or draft bills,
                # minus refunds), so several partial bills can be issued.
                qty_to_invoice = line._l10n_ro_reception_in_progress_qty_to_invoice()
                if qty_to_invoice <= 0:
                    continue
                if pending_section:
                    line_vals = pending_section._prepare_account_move_line()
                    line_vals.update({"sequence": sequence})
                    invoice_vals["invoice_line_ids"].append((0, 0, line_vals))
                    sequence += 1
                    pending_section = None
                line_vals = line._prepare_account_move_line()
                line_vals.update({"quantity": qty_to_invoice})
                line_vals.update({"sequence": sequence})
                invoice_vals["invoice_line_ids"].append((0, 0, line_vals))
                sequence += 1
            if any(
                cmd[2].get("display_type") not in ("line_section", "line_subsection")
                for cmd in invoice_vals["invoice_line_ids"]
            ):
                invoice_vals_list.append(invoice_vals)

        if not invoice_vals_list:
            raise UserError(
                self.env._(
                    "There is nothing left to bill as Reception in Progress: all"
                    " the ordered quantities are already billed."
                )
            )

        # 2) group by (company_id, partner_id, currency_id) for batch creation
        new_invoice_vals_list = []
        for _grouping_keys, invoices in groupby(
            invoice_vals_list,
            key=lambda x: (
                x.get("company_id"),
                x.get("partner_id"),
                x.get("currency_id"),
            ),
        ):
            origins = set()
            ref_invoice_vals = None
            for invoice_vals in invoices:
                if not ref_invoice_vals:
                    ref_invoice_vals = invoice_vals
                else:
                    ref_invoice_vals["invoice_line_ids"] += invoice_vals[
                        "invoice_line_ids"
                    ]
                origins.add(invoice_vals["invoice_origin"])
            ref_invoice_vals.update({"invoice_origin": ", ".join(origins)})
            new_invoice_vals_list.append(ref_invoice_vals)
        invoice_vals_list = new_invoice_vals_list

        # 3) Create invoices.
        moves = self.env["account.move"]
        AccountMove = self.env["account.move"].with_context(
            default_move_type="in_invoice"
        )
        for vals in invoice_vals_list:
            moves |= AccountMove.with_company(vals["company_id"]).create(vals)

        # 4) Some moves might actually be refunds: convert them if the total
        # amount is negative. We do this after the moves have been created
        # since we need taxes, etc. to know if the total is actually negative or not
        moves.filtered(
            lambda m: m.currency_id.round(m.amount_total) < 0
        ).action_switch_move_type()
        return self.action_view_invoice(moves)

    def action_create_invoice(self, attachment_ids=False):
        if len(self) == 1 and self.l10n_ro_reception_in_progress:
            self = self.with_context(
                l10n_ro_reception_in_progress=True, valued_type="reception_in_progress"
            )
        return super().action_create_invoice(attachment_ids=attachment_ids)


class PurchaseOrderLine(models.Model):
    _inherit = "purchase.order.line"

    def _l10n_ro_reception_in_progress_qty_to_invoice(self):
        """Ordered quantity not billed yet, rounded in the line UoM."""
        self.ensure_one()
        qty = self.product_uom_id.round(self.product_qty - self.qty_invoiced)
        return qty if qty > 0 else 0.0
