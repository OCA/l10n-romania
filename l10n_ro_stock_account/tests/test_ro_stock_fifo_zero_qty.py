# Copyright (C) 2026 NextERP Romania SRL
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).


class FifoZeroQtyCases:
    """An incoming move with nothing left to consume (its valued quantity is
    zero) must not be split off from the outgoing move: ``_split`` returns no
    values for a zero quantity, which used to raise ``IndexError: list index
    out of range`` in ``_l10n_ro_process_fifo_split``.

    ``_run_fifo_layers`` returns slices of the incoming moves making up the
    location stack - 19.0 has no ``stock.valuation.layer`` any more."""

    def _deliver(self, qty, index):
        sale = self.create_sale_order(
            {
                "currency_id": self.ron,
                "partner_id": self.customer_1,
                "product_id": self.product_fifo,
                "qty": qty,
                "stock_qty": qty,
                "inv_qty": qty,
                "price": 150,
                "inv_price": 150,
                "advance": 0,
                "discount": 0,
                "index": index,
            }
        )
        return sale.picking_ids.move_ids.filtered(
            lambda m: m.product_id == self.product_fifo and m.state == "done"
        )

    def _zero_out_reception(self, move):
        """Correct a validated reception down to zero: the move stays done and
        incoming, but it values nothing (``_get_valued_qty()`` is 0). Its stock
        is given back, so it no longer backs any quant."""
        line = move.move_line_ids[:1]
        line.write({"quantity": 0})
        move.invalidate_recordset(["quantity", "value"])
        self.assertEqual(move.state, "done")
        self.assertTrue(move.is_in)
        self.assertAlmostEqual(move._get_valued_qty(), 0.0)
        return move

    def test_fifo_process_split_skips_zero_quantity_slice(self):
        """``_l10n_ro_process_fifo_split`` must drop a zero-quantity slice and
        keep consuming the next one, instead of raising IndexError."""
        in_move = self._receive(10, 100, "zl_po")
        out_move = self.env["stock.move"].create(
            {
                "product_id": self.product_fifo.id,
                "product_uom_qty": 5,
                "product_uom": self.product_fifo.uom_id.id,
                "location_id": self.location.id,
                "location_dest_id": self.env.ref("stock.stock_location_customers").id,
                "company_id": self.env.company.id,
            }
        )
        out_move._action_confirm()
        out_move._action_assign()
        fifo_list = [
            {
                "move_id": False,
                "quantity": 0.0,
                "value": 0.0,
                "description": "Nothing left to consume",
            },
            {
                "move_id": in_move.id,
                "quantity": 5.0,
                "value": 500.0,
                "description": in_move.display_name,
            },
        ]
        # First slice: zero quantity -> skipped, nothing split off.
        split_vals, quantity = self.env["stock.move"]._l10n_ro_process_fifo_split(
            out_move, fifo_list, 5.0, []
        )
        self.assertEqual(
            split_vals, [], "A zero-quantity slice must not generate a split move"
        )
        self.assertAlmostEqual(
            quantity, 5.0, msg="The quantity left to assign must stay untouched"
        )
        self.assertEqual(len(fifo_list), 1, "The zero slice must be consumed")
        self.assertAlmostEqual(out_move.product_uom_qty, 5.0)

        # Second slice: covers the whole move -> valued, no split.
        split_vals, quantity = self.env["stock.move"]._l10n_ro_process_fifo_split(
            out_move, fifo_list, quantity, split_vals
        )
        self.assertEqual(split_vals, [])
        self.assertAlmostEqual(quantity, 0.0)
        self.assertAlmostEqual(out_move.value_manual, 500.0)

    def test_fifo_out_move_with_zero_valued_reception_in_stack(self):
        """An incoming move that values nothing must not show up in the FIFO
        stack, and a delivery exceeding the stock must still validate."""
        # Two receptions of 10 @ 100; the newer one is corrected down to 0.
        self._receive(10, 100, "zl_po1")
        self._zero_out_reception(self._receive(10, 100, "zl_po2"))
        product_at_loc = self.product_fifo.with_context(
            location=self.location.id, strict=True
        )
        self.assertAlmostEqual(
            product_at_loc.qty_available,
            10.0,
            msg="Only the first reception is left in stock",
        )

        # No zero-quantity slice may reach the outgoing split.
        slices = self.product_fifo.with_context(
            location=self.location.ids
        )._run_fifo_layers(15, location=self.location)
        self.assertTrue(slices)
        for fifo_slice in slices:
            self.assertGreater(
                fifo_slice["quantity"],
                0,
                f"No FIFO slice may have a zero quantity: {slices}",
            )

        # Delivering 15 with 10 on hand: 10 from the reception + 5 on negative
        # stock, valued at the standard price.
        out_moves = self._deliver(15, "zl_so")
        self.assertTrue(out_moves, "The delivery must be validated")
        self.assertAlmostEqual(sum(out_moves.mapped("quantity")), 15.0)
        self.assertAlmostEqual(
            sum(abs(value) for value in out_moves.mapped("value")),
            10 * 100 + 5 * self.product_fifo.standard_price,
        )

    def test_fifo_out_move_from_zero_value_layer(self):
        """Goods received free of charge make a FIFO layer worth 0, and the
        delivery consuming it must be valued at 0, not re-run on the stack
        (#1763)."""
        self._receive(10, 100, "zv_po1")
        first = self._deliver(10, "zv_so1")
        self.assertAlmostEqual(sum(abs(v) for v in first.mapped("value")), 1000.0)
        in_move = self._receive(5, 0, "zv_po2")
        self.assertAlmostEqual(in_move.value, 0.0)
        out_moves = self._deliver(5, "zv_so2")
        self.assertAlmostEqual(sum(out_moves.mapped("quantity")), 5.0)
        self.assertAlmostEqual(
            sum(abs(v) for v in out_moves.mapped("value")),
            0.0,
            msg="The delivery consumes the zero-value layer only",
        )

    def test_fifo_out_move_from_zero_value_layer_with_newer_layer(self):
        """The zero-value layer is consumed first even when a newer, valued
        layer is still in stock after the delivery (#1763)."""
        self._receive(5, 0, "zv2_po1")
        self._receive(5, 50, "zv2_po2")
        out_moves = self._deliver(5, "zv2_so")
        self.assertAlmostEqual(
            sum(abs(v) for v in out_moves.mapped("value")),
            0.0,
            msg="The delivery consumes the oldest, zero-value layer",
        )

    def test_fifo_out_move_split_over_a_zero_value_layer(self):
        """A delivery split over a valued layer and a free one: the part taken
        from the free layer is worth 0. Walking the stack again for it would
        start from its bottom and charge the valued layer twice."""
        self._receive(5, 50, "zv3_po1")
        self._receive(5, 0, "zv3_po2")
        out_moves = self._deliver(8, "zv3_so")
        self.assertAlmostEqual(sum(out_moves.mapped("quantity")), 8.0)
        self.assertEqual(
            sorted((m.quantity, round(abs(m.value), 2)) for m in out_moves),
            [(3.0, 0.0), (5.0, 250.0)],
        )

    def test_fifo_internal_transfer_from_zero_value_layer(self):
        """A transfer split over a free layer and a valued one: the part taken
        from the free layer moves no value, whatever the cost of the product is
        at that time."""
        self._receive(5, 0, "zv4_po1")
        self._receive(5, 50, "zv4_po2")
        self.assertGreater(self.product_fifo.standard_price, 0)
        destination = self.env["stock.location"].create(
            {
                "name": "Free goods shelf",
                "usage": "internal",
                "location_id": self.location.location_id.id,
                "company_id": self.env.company.id,
            }
        )
        move = self.env["stock.move"].create(
            {
                "product_id": self.product_fifo.id,
                "product_uom": self.product_fifo.uom_id.id,
                "product_uom_qty": 8,
                "location_id": self.location.id,
                "location_dest_id": destination.id,
                "company_id": self.env.company.id,
            }
        )
        move._action_confirm()
        move._set_quantity_done(8)
        move.picked = True
        moves = move._action_done()
        self.assertEqual(set(moves.mapped("state")), {"done"})
        self.assertEqual(set(moves.mapped("l10n_ro_move_type")), {"internal_transfer"})
        self.assertEqual(
            sorted((m.quantity, round(m.value, 2)) for m in moves),
            [(3.0, 150.0), (5.0, 0.0)],
        )
