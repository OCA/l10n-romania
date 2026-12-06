# Copyright (C) 2026 NextERP Romania
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo import api, models

LANDSCAPE_PAPERFORMAT = (
    "l10n_ro_stock_account_retail_picking_report.paperformat_retail_nir_landscape"
)


class IrActionsReport(models.Model):
    _inherit = "ir.actions.report"

    @api.model
    def _l10n_ro_retail_landscape(self, report, res_ids):
        """The shop reception has extra retail columns and is printed on
        landscape; the depot NIR and the aviz keep the company's format."""
        if report.report_name != "stock.report_deliveryslip" or not res_ids:
            return False
        pickings = self.env["stock.picking"].browse(res_ids).exists()
        return bool(pickings) and all(p.l10n_ro_retail_incoming for p in pickings)

    def get_paperformat(self):
        pf_xmlid = self.env.context.get("l10n_ro_retail_landscape_pf")
        if pf_xmlid:
            paperformat = self.env.ref(pf_xmlid, raise_if_not_found=False)
            if paperformat:
                return paperformat
        return super().get_paperformat()

    def _render_qweb_pdf_prepare_streams(self, report_ref, data, res_ids=None):
        if self._l10n_ro_retail_landscape(self._get_report(report_ref), res_ids):
            self = self.with_context(l10n_ro_retail_landscape_pf=LANDSCAPE_PAPERFORMAT)
        return super()._render_qweb_pdf_prepare_streams(
            report_ref, data, res_ids=res_ids
        )
