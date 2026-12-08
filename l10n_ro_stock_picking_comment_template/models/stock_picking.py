# Copyright (C) 2021 NextERP Romania
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).
import logging

from odoo import api, fields, models
from odoo.tools.safe_eval import safe_eval

_logger = logging.getLogger(__name__)


class StockPicking(models.Model):
    _inherit = ["stock.picking", "comment.template"]
    _name = "stock.picking"

    l10n_ro_delegate_id = fields.Many2one("res.partner", string="Delegate")
    l10n_ro_mean_transp = fields.Char(string="Mean transport")
    l10n_ro_validated_by_id = fields.Many2one(
        "res.users",
        string="Validated by",
        copy=False,
        readonly=True,
        help="User who validated the transfer. Printed as the stock "
        "responsible on the Romanian documents (NIR, aviz, consume voucher), "
        "whoever prints them.",
    )
    l10n_ro_stock_responsible_id = fields.Many2one(
        "res.users",
        string="Stock responsible",
        compute="_compute_l10n_ro_stock_responsible_id",
    )
    l10n_ro_accompanying_documents = fields.Char(
        string="Accompanying documents",
        compute="_compute_l10n_ro_accompanying_documents",
    )

    @api.depends("l10n_ro_validated_by_id", "write_uid")
    def _compute_l10n_ro_stock_responsible_id(self):
        """The user who validated the transfer, or - for transfers validated
        before the field existed or not validated yet - the last one who
        wrote on it. Never the user printing the document."""
        for picking in self:
            picking.l10n_ro_stock_responsible_id = (
                picking.l10n_ro_validated_by_id or picking.write_uid
            )

    def _l10n_ro_get_accompanying_documents(self):
        """Numbers of the papers the goods came with, printed on the NIR:
        the vendor reference and bill of the purchase order and, when the
        reception has them (e.g. typed at the till), the delivery note and
        vendor invoice numbers kept on the transfer."""
        self.ensure_one()
        docs = []
        purchase = self.purchase_id if "purchase_id" in self._fields else False
        if purchase:
            if purchase.partner_ref:
                docs.append(purchase.partner_ref)
            if purchase.invoice_ids:
                docs.append(purchase.invoice_ids[0].name)
        for fname in ("pos_notice_number", "pos_invoice_number"):
            if fname in self._fields and self[fname]:
                docs.append(self[fname])
        return list(dict.fromkeys(doc for doc in docs if doc))

    def _compute_l10n_ro_accompanying_documents(self):
        for picking in self:
            picking.l10n_ro_accompanying_documents = "; ".join(
                picking._l10n_ro_get_accompanying_documents()
            )

    def _action_done(self):
        res = super()._action_done()
        self.filtered(lambda p: p.state == "done").write(
            {"l10n_ro_validated_by_id": self.env.uid}
        )
        return res

    @api.onchange("l10n_ro_delegate_id")
    def on_change_delegate_id(self):
        if self.l10n_ro_delegate_id:
            self.l10n_ro_mean_transp = self.l10n_ro_delegate_id.l10n_ro_mean_transp

    def write(self, vals):
        "if modified the l10n_ro_mean_transp will write into delegate"
        l10n_ro_mean_transp = vals.get("l10n_ro_mean_transp", False)
        l10n_ro_delegate_id = vals.get("l10n_ro_delegate_id", False)
        if l10n_ro_mean_transp and l10n_ro_delegate_id:
            if (
                l10n_ro_mean_transp
                != self.env["res.partner"]
                .sudo()
                .browse(l10n_ro_delegate_id)
                .l10n_ro_mean_transp
            ):
                self.env["res.partner"].sudo().browse(l10n_ro_delegate_id).write(
                    {"l10n_ro_mean_transp": l10n_ro_mean_transp}
                )
        return super().write(vals)

    @api.depends("picking_type_id")
    def _compute_comment_template_ids(self):
        res = super()._compute_comment_template_ids()
        for record in self.filtered(lambda r: not r.comment_template_ids):
            templates = self.env["base.comment.template"].search(
                [
                    ("partner_ids", "=", False),
                    ("models", "=", self._name),
                ]
            )
            for template in templates:
                domain = safe_eval(template.domain)
                if not domain or record.filtered_domain(domain):
                    record.comment_template_ids = [(4, template.id)]
        return res

    def _l10n_ro_comment_templates(self, position):
        """Comment templates to print for a position, matched at render time.

        The stored ``comment_template_ids`` is recomputed on read and can come
        back empty (the recompute evaluates the templates' domain -- which
        leans on the non-stored ``is_l10n_ro_record`` -- in a context where it
        is not yet available), so the printed voucher lost its committee and
        signature blocks. The report asks for the templates directly instead:
        global ones (or ones without a partner), for this model and position,
        whose domain the picking satisfies.
        """
        self.ensure_one()
        templates = self.env["base.comment.template"].search(
            [
                ("models", "=", self._name),
                ("position", "=", position),
                "|",
                ("global_template", "=", True),
                ("partner_ids", "=", False),
            ]
        )
        result = self.env["base.comment.template"]
        for template in templates:
            domain = safe_eval(template.domain) if template.domain else []
            if not domain or self.filtered_domain(domain):
                result |= template
        return result
