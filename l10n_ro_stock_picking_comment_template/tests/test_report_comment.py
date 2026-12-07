# Copyright 2026 NextERP Romania SRL
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo.tests import new_test_user, tagged

from odoo.addons.l10n_ro_stock_account.tests.common import TestROStockCommon


@tagged("post_install", "-at_install")
class TestReportComment(TestROStockCommon):
    def test_stock_user_prints_comment(self):
        """A stock user who is not a mail template editor prints the
        picking with its comment templates (rendered as superuser)."""
        warehouse = self.env["stock.warehouse"].search(
            [("company_id", "=", self.env.company.id)], limit=1
        )
        picking_type = warehouse.in_type_id
        picking = self.env["stock.picking"].create(
            {
                "picking_type_id": picking_type.id,
                "partner_id": self.partner_a.id,
                "location_id": picking_type.default_location_src_id.id,
                "location_dest_id": picking_type.default_location_dest_id.id,
            }
        )
        template = self.env["base.comment.template"].create(
            {
                "name": "Reception committee",
                "position": "after_lines",
                "models": "stock.picking",
                "text": '<p>Committee <t t-out="object.name.upper()"/></p>',
            }
        )
        picking.comment_template_ids = template
        user = new_test_user(
            self.env,
            login="ro_stock_printer",
            groups="stock.group_stock_user",
            company_id=self.env.company.id,
        )
        self.assertFalse(user.has_group("mail.group_mail_template_editor"))
        html, _type = (
            self.env["ir.actions.report"]
            .with_user(user)
            ._render_qweb_html("stock.action_report_picking", picking.ids)
        )
        self.assertIn(f"Committee {picking.name.upper()}".encode(), html)
