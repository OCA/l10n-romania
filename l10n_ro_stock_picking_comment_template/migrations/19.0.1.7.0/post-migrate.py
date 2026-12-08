# Copyright 2026 NextERP Romania SRL
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""Reload the Romanian texts of the module.

The comment templates now print the user who validated the transfer (not
the one printing it) and the accompanying documents of the reception. A
module update keeps the Romanian text already in the database, which still
holds the old expressions, so the module's own Romanian terms are reloaded
over it.
"""

from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    if env["res.lang"].search_count([("code", "=", "ro_RO")]):
        env["ir.module.module"]._load_module_terms(
            ["l10n_ro_stock_picking_comment_template"], ["ro_RO"], overwrite=True
        )
