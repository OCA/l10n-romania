# Copyright (C) 2026 NextERP Romania
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo import Command
from odoo.tests import tagged

from odoo.addons.l10n_ro_stock_account.tests.common import TestROStockCommon


@tagged("post_install", "-at_install")
class TestRepairFifo(TestROStockCommon):
    """A part consumed on a repair order is valued per FIFO layer of the
    location it leaves, like any other outgoing move: one move per consumed
    layer, each at the value of its layer, all of them on the repair."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.customer_location = cls.env.ref("stock.stock_location_customers")
        cls.repair_type = cls.env["stock.picking.type"].search(
            [
                ("code", "=", "repair_operation"),
                ("company_id", "=", cls.env.company.id),
            ],
            limit=1,
        )

    def _repair_with_part(self, qty):
        repair = self.env["repair.order"].create(
            {
                "partner_id": self.customer_1.id,
                "picking_type_id": self.repair_type.id,
                "move_ids": [
                    Command.create(
                        {
                            "product_id": self.product_fifo.id,
                            "product_uom_qty": qty,
                            "repair_line_type": "add",
                            "location_id": self.location.id,
                        }
                    )
                ],
            }
        )
        repair.move_ids.location_id = self.location
        repair.action_validate()
        repair.action_repair_start()
        repair.move_ids.quantity = qty
        repair.move_ids.picked = True
        repair.action_repair_end()
        self.assertEqual(repair.state, "done")
        return repair

    def test_part_spanning_two_layers_is_split_per_layer(self):
        first = self._receive(10, 100, "rep_po1")
        second = self._receive(10, 150, "rep_po2")
        repair = self._repair_with_part(15)

        moves = repair.move_ids.filtered(lambda m: m.state == "done")
        self.assertEqual(len(moves), 2, "One move per consumed FIFO layer")
        self.assertEqual(sorted(moves.mapped("quantity")), [5.0, 10.0])
        self.assertAlmostEqual(
            sum(moves.mapped("value")),
            10 * 100 + 5 * 150,
            msg="10 units at 100 and 5 at 150, not an average",
        )
        by_qty = {move.quantity: move for move in moves}
        self.assertAlmostEqual(by_qty[10.0].price_unit, 100)
        self.assertAlmostEqual(by_qty[5.0].price_unit, 150)
        self.assertEqual(
            by_qty[10.0].l10n_ro_move_track_src_ids.src_move_id
            if "l10n_ro_move_track_src_ids" in moves._fields
            else first,
            first,
        )
        self.assertEqual(set(moves.mapped("repair_line_type")), {"add"})
        self.assertTrue(second)

    def test_part_from_one_layer_is_not_split(self):
        self._receive(10, 100, "rep_po3")
        repair = self._repair_with_part(4)

        moves = repair.move_ids.filtered(lambda m: m.state == "done")
        self.assertEqual(len(moves), 1)
        self.assertAlmostEqual(moves.value, 400)
        self.assertAlmostEqual(moves.price_unit, 100)
