# Copyright (C) 2026 NextERP Romania SRL
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).


class SharedStockEntryCases:
    """A picking books one stock entry for all its moves, so the total of the
    entry is the value of the picking. Each move must be read at its own value,
    not at that total."""

    def _shared_receive(self, product, qty, price):
        purchase = self._lc_two_steps_purchase(product, qty, price)
        self._lc_validate(purchase.picking_ids, qty)
        return purchase

    def _shared_picking(self, picking_type, destination, quantities):
        """Validate one picking moving several products out of the stock."""
        picking = self.env["stock.picking"].create(
            {
                "picking_type_id": picking_type.id,
                "location_id": self.location.id,
                "location_dest_id": destination.id,
                "move_ids": [
                    (
                        0,
                        0,
                        {
                            "product_id": product.id,
                            "product_uom_qty": qty,
                            "location_id": self.location.id,
                            "location_dest_id": destination.id,
                        },
                    )
                    for product, qty in quantities
                ],
            }
        )
        picking.action_confirm()
        picking.action_assign()
        for move in picking.move_ids:
            move._set_quantity_done(move.product_uom_qty)
        picking.move_ids.picked = True
        picking.button_validate()
        self.assertEqual(picking.state, "done")
        return picking

    def _shared_setup(self, price=10.0):
        self.product_shared = self.env["product.product"].create(
            {
                "name": "Product FIFO 2",
                "is_storable": True,
                "categ_id": self.category_marfa_fifo.id,
                "invoice_policy": "delivery",
                "purchase_method": "receive",
            }
        )
        purchase = self._shared_receive(self.product_fifo, 10, price)
        self._shared_receive(self.product_shared, 10, 100.0)
        return purchase

    def _shared_assert_booked(self, move, expected, base=None):
        """Read the move past the value the FIFO split saved on it, which is
        missing when the layer is worth 0."""
        self.assertAlmostEqual(move._get_value(ignore_manual_update=True), expected)
        data = move._get_value_data(ignore_manual_update=True, add_extra_value=False)
        self.assertAlmostEqual(data["value"], expected if base is None else base)

    def test_shared_entry_delivery_keeps_the_value_of_each_move(self):
        self._shared_setup()
        picking = self._shared_picking(
            self._lc_warehouse().out_type_id,
            self.env.ref("stock.stock_location_customers"),
            [(self.product_fifo, 4), (self.product_shared, 5)],
        )
        self.assertEqual(len(picking.move_ids.account_move_id), 1)
        for product, expected in ((self.product_fifo, 40), (self.product_shared, 500)):
            move = picking.move_ids.filtered(lambda m, p=product: m.product_id == p)
            self.assertAlmostEqual(move.value, expected)
            self._shared_assert_booked(move, expected)

    def test_shared_entry_free_transfer_stays_a_free_layer(self):
        """Goods received free of charge and transferred together with valued
        ones keep a layer worth 0 at the destination."""
        self._shared_setup(price=0.0)
        valuation = self.product_fifo.categ_id.property_stock_valuation_account_id
        destination = self.env["stock.location"].create(
            {
                "name": "Second store",
                "usage": "internal",
                "location_id": self.location.location_id.id,
                "company_id": self.env.company.id,
                "l10n_ro_property_stock_valuation_account_id": valuation.copy().id,
            }
        )
        picking = self._shared_picking(
            self._lc_warehouse().int_type_id,
            destination,
            [(self.product_fifo, 4), (self.product_shared, 5)],
        )
        self.assertTrue(picking.move_ids.account_move_id)
        move = picking.move_ids.filtered(lambda m: m.product_id == self.product_fifo)
        self.assertAlmostEqual(move.value, 0)
        self._shared_assert_booked(move, 0)
        self.assertAlmostEqual(
            self.product_fifo._run_fifo_value(
                4, at_date=move.date, location=destination
            ),
            0,
        )
        other = picking.move_ids - move
        self.assertAlmostEqual(other.value, 500)
        self._shared_assert_booked(other, 500)

    def test_shared_entry_landed_cost_after_the_delivery(self):
        """Two landed costs after a delivery add their share to the value of
        the delivered move, and nothing of the other goods delivered with it."""
        purchase = self._shared_setup()
        reception = purchase.picking_ids
        picking = self._shared_picking(
            self._lc_warehouse().out_type_id,
            self.env.ref("stock.stock_location_customers"),
            [(self.product_fifo, 4), (self.product_shared, 5)],
        )
        move = picking.move_ids.filtered(lambda m: m.product_id == self.product_fifo)
        other = picking.move_ids - move
        invoice = self._lc_bill(purchase)
        for amount, expected in ((20, 48), (30, 60)):
            self._lc_landed_cost(invoice, reception, amount)
            self.assertAlmostEqual(move.value, expected)
            self._shared_assert_booked(move, expected, base=40)
            self.assertAlmostEqual(other.value, 500)

    def test_shared_entry_landed_cost_validated_without_compute(self):
        """Validating a landed cost computes its missing lines, and the moves
        they reach are valued the same."""
        purchase = self._shared_setup()
        picking = self._shared_picking(
            self._lc_warehouse().out_type_id,
            self.env.ref("stock.stock_location_customers"),
            [(self.product_fifo, 4), (self.product_shared, 5)],
        )
        move = picking.move_ids.filtered(lambda m: m.product_id == self.product_fifo)
        cost = self.env["stock.landed.cost"].create(
            {
                "picking_ids": [(6, 0, purchase.picking_ids.ids)],
                "cost_lines": [
                    (
                        0,
                        0,
                        {
                            "name": "Transport",
                            "product_id": self.landed_cost.id,
                            "price_unit": 20,
                            "split_method": "equal",
                        },
                    )
                ],
            }
        )
        cost.button_validate()
        self.assertEqual(cost.state, "done")
        self.assertAlmostEqual(move.value, 48)
