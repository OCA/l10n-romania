# Copyright 2022 NextERP Romania
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html)

from odoo import api, fields, models
from odoo.http import request


class L10nRoIrUiMenu(models.Model):
    _inherit = "ir.ui.menu"

    is_l10n_ro_record = fields.Boolean()

    @api.model
    def _l10n_ro_menu_company(self):
        """Return the company the menus are loaded for.

        The webclient loads the menus through a plain HTTP GET
        (``/web/webclient/load_menus``), so ``allowed_company_ids`` is not in
        the context and ``env.company`` falls back to the user's default
        company. The company selected in the switcher only lives in the
        ``cids`` cookie, so read it from there (like ``web_studio`` does)."""
        company = self.env.company
        if request and not self.env.context.get("allowed_company_ids"):
            cids = request.cookies.get("cids") or ""
            user_company_ids = self.env.user._get_company_ids()
            company_ids = [
                int(cid)
                for cid in cids.replace(",", "-").split("-")
                if cid.isdigit() and int(cid) in user_company_ids
            ]
            if company_ids:
                company = self.env["res.company"].browse(company_ids[0])
        return company

    @api.model
    def load_menus(self, debug):
        """Hide the Romanian-specific menus (the ones defined by an
        ``l10n_ro*`` module) on non-Romanian companies, mirroring the way
        ``ir.actions.actions.get_bindings`` drops RO contextual actions.

        The filtering is done here and not in ``_visible_menu_ids`` because
        the standard ``load_menus`` is ormcached per user/debug/lang only, so
        a company dependent result computed below it would stick to whichever
        company loaded the menus first. The cached result is never mutated."""
        menus = super().load_menus(debug)
        if self._l10n_ro_menu_company()._check_is_l10n_ro_record():
            return menus
        menu_ids = [key for key in menus if isinstance(key, int)]
        to_hide = set(
            self.env["ir.model.data"]
            .sudo()
            .search(
                [
                    ("model", "=", "ir.ui.menu"),
                    ("res_id", "in", menu_ids),
                    ("module", "=like", "l10n_ro%"),
                ]
            )
            .mapped("res_id")
        )
        if not to_hide:
            return menus
        # hide the submenus of the RO menus as well
        stack = list(to_hide)
        while stack:
            for child_id in menus.get(stack.pop(), {}).get("children", []):
                if child_id not in to_hide:
                    to_hide.add(child_id)
                    stack.append(child_id)
        result = {}
        for key, menu in menus.items():
            if key in to_hide:
                continue
            menu = dict(menu)
            if menu.get("children"):
                menu["children"] = [
                    child_id for child_id in menu["children"] if child_id not in to_hide
                ]
            result[key] = menu
        return result
