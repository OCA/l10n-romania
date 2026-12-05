# Copyright (C) 2026 NextERP Romania SRL
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).


class FifoTotalValueCases:
    def _l10n_ro_move_now(self, src, dest, qty):
        move = self.env["stock.move"].create(
            {
                "product_id": self.product_fifo.id,
                "product_uom_qty": qty,
                "product_uom": self.product_fifo.uom_id.id,
                "location_id": src.id,
                "location_dest_id": dest.id,
                "company_id": self.env.company.id,
            }
        )
        move._action_confirm()
        move._action_assign()
        move.move_line_ids.write({"location_id": src.id})
        move.picked = True
        move._action_done()
        return move

    def test_fifo_product_total_value_per_location(self):
        """``product.total_value`` is the sum of the per-location FIFO
        values, the same as the quants' (#1765)."""
        customers = self.env.ref("stock.stock_location_customers")
        self._receive(10, 10, "tv_po1")
        self._l10n_ro_move_now(self.location, self.location_sub_1, 10)
        self._receive(10, 20, "tv_po2")
        self._l10n_ro_move_now(self.location, customers, 10)
        quants = self.env["stock.quant"].search(
            [
                ("product_id", "=", self.product_fifo.id),
                ("location_id.usage", "=", "internal"),
            ]
        )
        self.assertAlmostEqual(sum(quants.mapped("quantity")), 10.0)
        self.assertAlmostEqual(sum(quants.mapped("value")), 100.0)
        product = self.product_fifo.with_company(self.env.company)
        product.invalidate_recordset(["total_value"])
        self.assertAlmostEqual(product.total_value, 100.0)
