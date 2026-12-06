# Copyright (C) 2026 NextERP Romania
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo import api, models


class ReportRetailManagement(models.AbstractModel):
    _name = "report.l10n_ro_stock_account_retail_report.report_retail_mgmt"
    _description = "Retail Management Report (14-3-14)"

    @api.model
    def _get_report_values(self, docids, data=None):
        # Whoever can read the wizard may print it: the ACL keeps it to
        # stock and accounting managers. The ledger and the general ledger
        # are then read in sudo, so the figures do not depend on the
        # printer's access to journal items.
        wizards = self.env["l10n.ro.stock.retail.management.wizard"].browse(docids)
        wizards.check_access("read")
        return {
            "doc_ids": docids,
            "doc_model": "l10n.ro.stock.retail.management.wizard",
            "docs": wizards,
            "report_data": {w.id: w.sudo()._report_data() for w in wizards},
        }
