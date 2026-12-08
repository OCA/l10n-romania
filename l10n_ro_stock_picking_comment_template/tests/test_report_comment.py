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

    def test_after_lines_signature_table_compact(self):
        """The Romanian after-lines templates render a compact signature
        table that is never split across pages."""
        xmlids = [
            "l10n_ro_picking_out_down",
            "l10n_ro_picking_in_down",
            "l10n_ro_picking_consume_down",
            "l10n_ro_picking_internTransfer_down",
        ]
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
        self.env["res.lang"]._activate_lang("ro_RO")
        self.env["ir.module.module"]._load_module_terms(
            ["l10n_ro_stock_picking_comment_template"], ["ro_RO"], overwrite=True
        )
        for xmlid in xmlids:
            template = self.env.ref(f"l10n_ro_stock_picking_comment_template.{xmlid}")
            self.assertEqual(template.position, "after_lines")
            text = template.with_context(lang="ro_RO").text or ""
            for rendered in (text, picking.render_comment(template)):
                rendered = str(rendered).strip()
                with self.subTest(xmlid=xmlid):
                    self.assertTrue(rendered.startswith("<table"), rendered[:80])
                    self.assertIn("page-break-inside: avoid;", rendered)
                    self.assertNotIn("<br/><br/><br/>", rendered)
                    self.assertNotIn("<br><br><br>", rendered)

    def test_reception_signed_by_validator(self):
        """The NIR shows as stock responsible the user who validated the
        reception, not the one printing it, and lists the accompanying
        documents of the purchase."""
        validator = new_test_user(
            self.env,
            login="ro_stock_validator",
            name="Validator Depozit",
            groups="stock.group_stock_user",
            company_id=self.env.company.id,
        )
        printer = new_test_user(
            self.env,
            login="ro_stock_printer2",
            name="Printer Office",
            groups="stock.group_stock_user",
            company_id=self.env.company.id,
        )
        purchase = self.env["purchase.order"].create(
            {
                "partner_id": self.supplier_1.id,
                "partner_ref": "AVZ-123",
                "order_line": [
                    (
                        0,
                        0,
                        {
                            "product_id": self.product_fifo.id,
                            "product_qty": 2,
                            "price_unit": 10,
                        },
                    )
                ],
            }
        )
        purchase.button_confirm()
        picking = purchase.picking_ids
        self.assertFalse(picking.l10n_ro_validated_by_id)
        picking.move_ids._set_quantity_done(2)
        picking.move_ids.picked = True
        picking.with_user(validator).sudo().button_validate()
        self.assertEqual(picking.state, "done")
        self.assertEqual(picking.l10n_ro_validated_by_id, validator)
        # Someone else edits the transfer afterwards: still the validator.
        picking.with_user(printer).sudo().l10n_ro_mean_transp = "B-01-XYZ"
        self.assertEqual(picking.l10n_ro_stock_responsible_id, validator)
        self.assertIn("AVZ-123", picking.l10n_ro_accompanying_documents)

        after = self.env.ref(
            "l10n_ro_stock_picking_comment_template.l10n_ro_picking_in_down"
        )
        before = self.env.ref(
            "l10n_ro_stock_picking_comment_template.l10n_ro_picking_in_up"
        )
        rendered = str(
            picking.with_user(printer).sudo().render_comment(after, engine="qweb")
        )
        self.assertIn("Validator Depozit", rendered)
        self.assertNotIn("Printer Office", rendered)
        rendered = str(
            picking.with_user(printer).sudo().render_comment(before, engine="qweb")
        )
        self.assertIn("AVZ-123", rendered)
