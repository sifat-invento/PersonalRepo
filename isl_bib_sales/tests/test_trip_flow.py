from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import BibSalesCommon


@tagged('post_install', '-at_install', 'bib', 'bib_e2e')
class TestTripFlow(BibSalesCommon):
    """Sales BRD 5.8: trip of delivery orders. Draft -> Waiting Approval -> Scheduled -> In Transit -> Completed."""

    # ---------------------------------------------------------------- planning
    def test_only_delivery_orders_on_trip(self):
        order = self.confirm(self.make_order())
        pick = order.picking_ids
        trip = self.make_trip(self.env['stock.picking'])
        with self.assertRaises(UserError):
            pick.write({'batch_id': trip.id})

    def test_delivery_cannot_be_validated_by_hand(self):
        _order, delivery = self.ready_delivery()
        with self.assertRaises(UserError):
            delivery.button_validate()

    def test_submit_requires_vehicle_driver_deliveries(self):
        _order, delivery = self.ready_delivery()
        trip = self.make_trip(delivery)
        trip.vehicle_id = False
        with self.assertRaises(UserError):
            trip.action_isl_submit_trip()

    def test_direct_confirm_blocked_and_approval_by_logistics(self):
        _order, delivery = self.ready_delivery()
        trip = self.make_trip(delivery)
        with self.assertRaises(UserError):
            trip.action_confirm()
        trip.action_isl_submit_trip()
        self.assertEqual(trip.isl_trip_status, 'to_approve')
        trip.action_isl_approve_trip()
        self.assertEqual(trip.isl_trip_status, 'scheduled')

    def test_reject_sends_back_to_draft(self):
        _order, delivery = self.ready_delivery()
        trip = self.make_trip(delivery)
        trip.action_isl_submit_trip()
        trip.action_isl_reject_trip()
        self.assertEqual(trip.isl_trip_status, 'draft')

    def test_approve_creates_ready_invoices(self):
        order, delivery = self.ready_delivery()
        trip = self.make_trip(delivery)
        trip.action_isl_submit_trip()
        trip.action_isl_approve_trip()
        invoice = order.invoice_ids
        self.assertEqual(len(invoice), 1)
        self.assertEqual(invoice.isl_invoice_status, 'ready')
        self.assertEqual(delivery.isl_invoice_id, invoice)
        self.assertIn('·', delivery.isl_invoice_ref)

    def test_print_only_after_approval(self):
        _order, delivery = self.ready_delivery()
        trip = self.make_trip(delivery)
        with self.assertRaises(UserError):
            trip.action_isl_print_trip_documents()
        trip.action_isl_submit_trip()
        trip.action_isl_approve_trip()
        action = trip.action_isl_print_trip_documents()
        self.assertIn('/isl_bib_sales/trip_documents/batch/%s' % trip.id, action['url'])
        self.assertTrue(delivery.isl_documents_printed)
        self.assertTrue(delivery.action_isl_print_trip_documents()['url'].endswith(str(delivery.id)))

    # ---------------------------------------------------------------- departure
    def test_start_trip_loads_goods_into_transit(self):
        _order, delivery = self.ready_delivery()
        trip = self.start_trip(delivery)
        self.assertEqual(trip.isl_trip_status, 'in_transit')
        self.assertTrue(trip.isl_departure_time)
        load = trip.isl_loaded_picking_ids
        self.assertEqual(load.picking_type_id, self.transit_type)
        self.assertEqual(load.state, 'done')
        self.assertEqual(delivery.location_id, self.transit_loc)
        self.assertEqual(delivery.state, 'assigned')
        self.assertEqual(self.qty_at(self.prod_a, self.transit_loc), 10)
        self.assertEqual(load.isl_last_trip_id, trip)
        self.assertIn(trip.name, load.origin)

    def test_transit_transfer_cannot_be_validated_by_hand(self):
        order = self.confirm(self.make_order())
        delivery = self.validate_pick(order)
        trip = self.make_trip(delivery)
        trip.action_isl_submit_trip()
        trip.action_isl_approve_trip()
        load = delivery._isl_create_transit_load()
        with self.assertRaises(UserError):
            load.button_validate()

    def test_record_requires_trip_in_transit(self):
        _order, delivery = self.ready_delivery()
        trip = self.make_trip(delivery)
        trip.action_isl_submit_trip()
        trip.action_isl_approve_trip()
        with self.assertRaises(UserError):
            self.record(delivery, 'delivered')

    # ---------------------------------------------------------------- outcomes
    def test_fully_delivered(self):
        order, delivery = self.ready_delivery()
        self.start_trip(delivery)
        self.record(delivery, 'delivered')
        self.assertEqual(delivery.state, 'done')
        self.assertEqual(delivery.isl_delivery_status, 'delivered')
        self.assertEqual(order.order_line.mapped('qty_delivered'), [10.0, 4.0])
        self.assertTrue(delivery.isl_attachment_ids)
        self.assertEqual(self.qty_at(self.prod_a, self.transit_loc), 0)

    def test_partially_delivered(self):
        order, delivery = self.ready_delivery()
        trip = self.start_trip(delivery)
        self.record(delivery, 'partial', {self.prod_a: 6}, reason="damaged carton")
        self.assertEqual(delivery.state, 'done')
        self.assertEqual(delivery.isl_delivery_status, 'partial')
        remainder = delivery.backorder_ids
        self.assertEqual(len(remainder), 1)
        self.assertEqual(remainder.location_id, self.output_loc)
        self.assertEqual(remainder.state, 'assigned')
        self.assertEqual(remainder.move_ids.filtered(lambda m: m.product_id == self.prod_a).product_uom_qty, 4)
        self.assertIn(remainder, trip.isl_undelivered_picking_ids)
        self.assertEqual(order.order_line.filtered(lambda l: l.product_id == self.prod_a).qty_delivered, 6)
        self.assertEqual(self.qty_at(self.prod_a, self.transit_loc), 0)
        returns = trip.isl_chain_return_ids
        self.assertEqual(returns.picking_type_id, self.transit_return_type)
        # Stop Details figures
        move = delivery.move_ids.filtered(lambda m: m.product_id == self.prod_a)
        self.assertEqual((move.isl_stop_qty, move.isl_stop_delivered_qty, move.isl_stop_remaining_qty), (10, 6, 4))

    def test_not_delivered(self):
        order, delivery = self.ready_delivery()
        trip = self.start_trip(delivery)
        self.record(delivery, 'not_delivered', reason="shop closed", attach=False)
        self.assertEqual(delivery.isl_delivery_status, 'not_delivered')
        self.assertEqual(delivery.state, 'assigned')
        self.assertEqual(delivery.location_id, self.output_loc)
        self.assertEqual(self.qty_at(self.prod_a, self.transit_loc), 0)
        self.assertFalse(any(order.order_line.mapped('qty_delivered')))
        self.assertEqual(trip.isl_chain_return_ids.state, 'done')

    def test_record_delivery_validations(self):
        _order, delivery = self.ready_delivery()
        self.start_trip(delivery)
        Wizard = self.env['isl.trip.delivery.wizard'].with_context(default_picking_id=delivery.id)
        with self.assertRaises(UserError):
            Wizard.create({}).action_confirm()                       # no result chosen
        with self.assertRaises(UserError):
            Wizard.create({'outcome': 'delivered'}).action_confirm()  # no documents
        wizard = Wizard.create({'outcome': 'partial', 'reason': 'x', 'attachment_ids': [(4, self.attachment().id)]})
        with self.assertRaises(UserError):
            wizard.action_confirm()                                   # partial with everything full
        wizard = Wizard.create({'outcome': 'partial', 'attachment_ids': [(4, self.attachment().id)]})
        wizard.line_ids[0].delivered_qty = 1
        with self.assertRaises(UserError):
            wizard.action_confirm()                                   # partial without reason
        wizard = Wizard.create({'outcome': 'not_delivered'})
        with self.assertRaises(UserError):
            wizard.action_confirm()                                   # not delivered without reason
        wizard = Wizard.create({'outcome': 'partial', 'reason': 'x', 'attachment_ids': [(4, self.attachment().id)]})
        wizard.line_ids[0].delivered_qty = wizard.line_ids[0].ordered_qty + 1
        with self.assertRaises(UserError):
            wizard.action_confirm()                                   # more than loaded

    def test_saved_result_is_final(self):
        _order, delivery = self.ready_delivery()
        self.start_trip(delivery)
        self.record(delivery, 'delivered')
        with self.assertRaises(UserError):
            delivery.action_isl_open_delivered()

    # ---------------------------------------------------------------- end of trip
    def test_end_trip_blocked_while_stop_pending(self):
        _order, delivery = self.ready_delivery()
        trip = self.start_trip(delivery)
        with self.assertRaises(UserError):
            trip.action_isl_end_trip()
        self.assertEqual(trip.isl_trip_status, 'in_transit')

    def test_end_trip_completes_and_splits_back_to_dispatch(self):
        _o1, d1 = self.ready_delivery()
        _o2, d2 = self.ready_delivery(customer=self.customer_fmcg_2)
        trip = self.start_trip(d1 | d2)
        self.record(d1, 'delivered')
        self.record(d2, 'not_delivered', reason="closed", attach=False)
        self.assertEqual(trip.isl_trip_status, 'in_transit', "only End Trip completes a trip")
        trip.action_isl_end_trip()
        self.assertEqual(trip.isl_trip_status, 'completed')
        self.assertEqual(trip.picking_ids, d1)
        self.assertIn(d2, trip.isl_undelivered_picking_ids)
        self.assertIn('Trip ended', trip.message_ids[0].body)
        with self.assertRaises(UserError):
            trip.action_cancel()

    def test_redispatch_on_next_trip(self):
        order, delivery = self.ready_delivery()
        trip1 = self.start_trip(delivery)
        self.record(delivery, 'not_delivered', reason="closed", attach=False)
        trip1.action_isl_end_trip()
        trip2 = self.start_trip(delivery, vehicle=self.vehicle_2)
        self.assertEqual(delivery.isl_delivery_status, 'pending')
        self.record(delivery, 'delivered')
        trip2.action_isl_end_trip()
        self.assertEqual(delivery.state, 'done')
        self.assertEqual(order.order_line.mapped('qty_delivered'), [10.0, 4.0])
        self.assertEqual(delivery.batch_id, trip2)
        self.assertIn(delivery, trip1.isl_undelivered_picking_ids)

    def test_cancel_and_return_to_stock(self):
        order, delivery = self.ready_delivery()
        trip = self.start_trip(delivery)
        self.record(delivery, 'not_delivered', reason="order cancelled", attach=False)
        trip.action_isl_end_trip()
        stock_before = self.qty_at(self.prod_a, self.stock_loc)
        self.env['isl.delivery.cancel.wizard'].create({'picking_id': delivery.id, 'reason': 'customer cancelled'}).action_confirm()
        self.assertEqual(delivery.state, 'cancel')
        self.assertEqual(self.qty_at(self.prod_a, self.stock_loc), stock_before + 10)
        self.assertEqual(self.qty_at(self.prod_a, self.output_loc), 0)
        rts = self.env['stock.picking'].search([('picking_type_id', '=', self.rts_type.id), ('origin', 'like', delivery.name)])
        self.assertEqual(rts.state, 'done')

    def test_cancel_to_stock_only_after_trip(self):
        _order, delivery = self.ready_delivery()
        with self.assertRaises(UserError):
            delivery.action_isl_cancel_to_stock()

    def test_orders_button_and_chain(self):
        order, delivery = self.ready_delivery()
        trip = self.start_trip(delivery)
        self.record(delivery, 'partial', {self.prod_a: 5}, reason="short")
        self.assertEqual(trip.isl_delivery_count, 1, "one sales order = one count, remainder included")
        transfers = self.env['stock.picking'].search(trip.action_isl_view_stops()['domain'])
        kinds = set(transfers.picking_type_id.mapped('sequence_code'))
        self.assertTrue({'PICK', 'OUT', 'TRN', 'TRR'} <= kinds)
        self.assertEqual(transfers.sale_id, order)

    # ---------------------------------------------------------------- warnings
    def test_vehicle_busy_warning(self):
        _o1, d1 = self.ready_delivery()
        _o2, d2 = self.ready_delivery(customer=self.customer_fmcg_2)
        self.start_trip(d1)
        trip2 = self.make_trip(d2)
        self.assertTrue(trip2.isl_vehicle_warning)
        trip2.vehicle_id = self.vehicle_2
        trip2.driver_id = self.env['res.partner'].create({'name': 'Other Driver'})
        self.assertFalse(trip2.isl_vehicle_warning)

    def test_invoice_quantity_above_delivered_warning(self):
        order, delivery = self.ready_delivery()
        trip = self.make_trip(delivery)
        trip.action_isl_submit_trip()
        trip.action_isl_approve_trip()
        trip.action_isl_start_trip()
        invoice = order.invoice_ids
        self.assertNotIn('isl_qty_above_delivered', invoice._get_alerts(), "no warning before the result is known")
        self.record(delivery, 'partial', {self.prod_a: 7}, reason="short")
        self.assertIn('isl_qty_above_delivered', invoice._get_alerts())
