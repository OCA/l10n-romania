# Copyright (C) 2026 NextERP Romania
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo.tests import tagged

from odoo.addons.point_of_sale.tests.common import TestPoSCommon


@tagged("post_install", "-at_install")
class TestPosRefundLots(TestPoSCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.basic_config
        cls.product = cls.create_product("Whisky", cls.categ_basic, 100, 50)
        cls.product.write({"is_storable": True, "tracking": "lot"})
        cls.lot = cls.env["stock.lot"].create(
            {"name": "LOT-REAL", "product_id": cls.product.id}
        )
        cls.stock_location = cls.config.picking_type_id.default_location_src_id
        cls.env["stock.quant"]._update_available_quantity(
            cls.product, cls.stock_location, 10, lot_id=cls.lot
        )
        cls.config.picking_type_id.write(
            {"use_create_lots": False, "use_existing_lots": True}
        )

    def _sell(self, lot_name, qty=1, **line):
        order = self.create_ui_order_data(
            [
                {
                    "product": self.product,
                    "quantity": qty,
                    "pack_lot_ids": [(0, 0, {"lot_name": lot_name})]
                    if lot_name
                    else [],
                    **line,
                }
            ]
        )
        result = self.env["pos.order"].sync_from_ui([order])
        return self.env["pos.order"].browse(result["pos.order"][0]["id"])

    def test_return_takes_back_the_lot_of_the_receipt(self):
        """A return made without lots takes back the lot of the refunded
        line, so the goods come back on the shelf with it."""
        self.open_new_session()
        sale = self._sell("LOT-REAL", qty=2)
        refund = self._sell(False, qty=-2, refunded_orderline_id=sale.lines.id)
        self.assertEqual(refund.lines.pack_lot_ids.mapped("lot_name"), ["LOT-REAL"])
        self.assertEqual(refund.picking_ids.state, "done")
        self.assertEqual(refund.picking_ids.move_line_ids.lot_id, self.lot)
