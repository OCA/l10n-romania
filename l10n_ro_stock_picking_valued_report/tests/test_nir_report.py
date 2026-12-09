# Copyright (C) 2026 NextERP Romania
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

"""Romanian goods receipt note (NIR) printed inside the shared delivery slip."""

import logging

from odoo.tests import new_test_user, tagged

from .common import TestStockPickingValued

_logger = logging.getLogger(__name__)


@tagged("post_install", "-at_install")
class TestNirReport(TestStockPickingValued):
    @classmethod
    @TestStockPickingValued.setup_country("ro")
    def setUpClass(cls):
        super().setUpClass()
        # A NIR is always rendered in Romanian, which requires the language to
        # be installed.
        cls.env["res.lang"]._activate_lang("ro_RO")
        cls.uom_unit = cls.env.ref("uom.product_uom_unit")
        cls.uom_pack5 = cls.env["uom.uom"].create(
            {
                "name": "Pack of 5",
                "relative_uom_id": cls.uom_unit.id,
                "relative_factor": 5.0,
            }
        )
        cls.product = cls.env["product.product"].create(
            {
                "name": "Toscanello receipt",
                "is_storable": True,
                "categ_id": cls.category_marfa_fifo.id,
                "purchase_method": "receive",
                "uom_id": cls.uom_unit.id,
                "uom_ids": [(6, 0, [cls.uom_pack5.id])],
                "weight": 0.1,
            }
        )
        cls.supplier_location = cls.env.ref("stock.stock_location_suppliers")
        cls.warehouse = cls.location.warehouse_id

    def _receive(self, qty, unit_price, packaging_uom=None):
        self.product.standard_price = unit_price
        picking = self.env["stock.picking"].create(
            {
                "picking_type_id": self.warehouse.in_type_id.id,
                "location_id": self.supplier_location.id,
                "location_dest_id": self.location.id,
            }
        )
        move_vals = {
            "picking_id": picking.id,
            "product_id": self.product.id,
            "product_uom": self.uom_unit.id,
            "product_uom_qty": qty,
            "location_id": self.supplier_location.id,
            "location_dest_id": self.location.id,
        }
        if packaging_uom:
            move_vals["packaging_uom_id"] = packaging_uom.id
        self.env["stock.move"].create(move_vals)
        picking.action_confirm()
        picking.action_assign()
        for move in picking.move_ids:
            move._set_quantity_done(qty)
            move.picked = True
        picking.button_validate()
        return picking

    def test_nir_flags_and_number(self):
        picking = self._receive(100, 2.0)
        self.assertTrue(picking.l10n_ro_is_nir)
        # The NIR is identified by the picking name; no separate number.
        self.assertTrue(picking.name)

    def test_nir_report_lines_and_packages(self):
        picking = self._receive(100, 2.0, packaging_uom=self.uom_pack5)
        lines = picking._l10n_ro_nir_report_lines()
        self.assertEqual(len(lines), 1)
        line = lines[0]
        self.assertEqual(line["position"], 1)
        self.assertAlmostEqual(line["quantity"], 100.0)
        self.assertAlmostEqual(line["purchase_value"], 200.0, places=2)
        # Subtotal = purchase value + additional charges (net, excl. VAT).
        self.assertAlmostEqual(
            line["subtotal"],
            line["purchase_value"] + line["additional_charges"],
            places=2,
        )
        # Total = subtotal + VAT.
        self.assertAlmostEqual(line["total"], line["subtotal"] + line["tax"], places=2)
        # 100 units in packs of 5 -> 20 packages.
        self.assertAlmostEqual(line["packages"], 20.0, places=2)
        self.assertAlmostEqual(line["weight"], 10.0, places=2)

    def test_nir_renders_in_shared_slip(self):
        """The NIR prints through the shared delivery slip, with a single
        clean title and the twelve-column table."""
        picking = self._receive(100, 2.0, packaging_uom=self.uom_pack5)
        report = self.env["ir.actions.report"]._render_qweb_html(
            "stock.report_deliveryslip", picking.ids
        )
        html = report[0].decode() if isinstance(report[0], bytes) else report[0]
        # The NIR is forced to Romanian (see test_nir_forces_romanian), so the
        # standard incoming title renders through its Romanian translation.
        nir_title = "Notă de recepție mărfuri"
        self.assertIn(nir_title, html)
        self.assertEqual(
            html.count(nir_title),
            1,
            "The NIR title must appear exactly once (no double title)",
        )
        self.assertIn(picking.name, html)
        # The NIR table and its columns, asserted on the language-independent
        # ``name`` anchors so the check does not depend on the translation.
        self.assertIn("l10n_ro_nir_table", html)
        self.assertIn("th_nir_purchase", html)
        self.assertIn("th_nir_charges", html)
        self.assertIn("TOTAL NIR", html)

    def _render_slip(self, picking):
        report = self.env["ir.actions.report"]._render_qweb_html(
            "stock.report_deliveryslip", picking.ids
        )
        return report[0].decode() if isinstance(report[0], bytes) else report[0]

    def test_nir_total_row_and_ro_number_format(self):
        """TOTAL NIR is the last body row (a tfoot is repeated on every PDF
        page), carries no quantity total and amounts follow the Romanian
        number format."""
        picking = self._receive(1000, 1.01667)
        html = self._render_slip(picking)
        table = html[html.index('name="l10n_ro_nir_table"') :]
        table = table[: table.index("</table>")]
        self.assertNotIn("<tfoot", table)
        self.assertIn("TOTAL NIR", table[table.index("<tbody") :])
        qty_cell = table[table.index('name="tf_nir_qty"') :]
        self.assertTrue(qty_cell.split(">", 1)[1].lstrip().startswith("</td>"))
        self.assertIn("1.016,67", table)
        self.assertNotIn("1,016.67", table)

    def test_slip_date_done_without_time(self):
        """A shipping date copied from an accounting date (midnight UTC)
        prints as a date, not as 30.11.2026 02:00."""
        self.env.user.tz = "Europe/Bucharest"
        picking = self._receive(10, 1.0)
        picking.date_done = "2026-11-30 00:00:00"
        html = self._render_slip(picking)
        self.assertIn("30.11.2026", html)
        self.assertNotIn("02:00", html)

    def test_nir_forces_romanian(self):
        picking = self._receive(10, 1.0)
        Report = self.env["ir.actions.report"]
        slip_env = Report._l10n_ro_picking_report_env("stock.report_deliveryslip")
        self.assertEqual(picking.with_env(slip_env.env)._get_report_lang(), "ro_RO")

    def _move_in(self, source, picking_type):
        """Bring 5 units from ``source`` into stock on ``picking_type``."""
        picking = self.env["stock.picking"].create(
            {
                "picking_type_id": picking_type.id,
                "location_id": source.id,
                "location_dest_id": self.location.id,
            }
        )
        self.env["stock.move"].create(
            {
                "picking_id": picking.id,
                "product_id": self.product.id,
                "product_uom": self.uom_unit.id,
                "product_uom_qty": 5,
                "location_id": source.id,
                "location_dest_id": self.location.id,
            }
        )
        picking.action_confirm()
        picking.move_ids.quantity = 5
        picking.move_ids.picked = True
        picking.button_validate()
        return picking

    def test_nir_customer_return_on_receipts(self):
        """Goods coming back from a customer are received with a NIR."""
        picking = self._move_in(
            self.env.ref("stock.stock_location_customers"),
            self.warehouse.in_type_id,
        )
        self.assertTrue(picking.l10n_ro_is_nir)

    def test_nir_not_for_inventory_gain_on_receipts(self):
        """An inventory gain booked on a receipts operation is not a NIR."""
        picking = self._move_in(
            self.product.property_stock_inventory, self.warehouse.in_type_id
        )
        self.assertFalse(picking.l10n_ro_is_nir)

    def test_nir_reception_on_internal_operation(self):
        """A reception from a supplier is a NIR whatever the operation type."""
        picking = self._move_in(self.supplier_location, self.warehouse.int_type_id)
        self.assertTrue(picking.l10n_ro_is_nir)

    def test_nir_printed_by_stock_user(self):
        """A stock user who does not manage inventory (a cashier, a shop
        manager) prints the valued NIR: the values and landed costs are
        read for the report only."""
        picking = self._receive(10, 2.0)
        user = new_test_user(
            self.env,
            login="ro_nir_printer",
            groups="stock.group_stock_user",
            company_id=self.env.company.id,
        )
        self.assertFalse(user.has_group("stock.group_stock_manager"))
        picking.invalidate_recordset()
        picking.move_line_ids.invalidate_recordset()
        html, _type = (
            self.env["ir.actions.report"]
            .with_user(user)
            ._render_qweb_html("stock.report_deliveryslip", picking.ids)
        )
        self.assertIn(picking.name.encode(), html)
