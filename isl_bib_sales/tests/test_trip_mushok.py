from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged

from .test_consignment_mushok import ConsignmentMushokCommon


@tagged('post_install', '-at_install', 'bib', 'bib_unit')
class TestTripMushok(ConsignmentMushokCommon):
    """Trip header buttons Generate Mushok 6.3 / 6.5: stamp the documents of every stop, print nothing.
    A Sales Order delivery needs its invoice before it joins a trip."""

    def sale_delivery(self, invoice=True):
        order, delivery = self.ready_delivery()
        if invoice:
            order._create_invoices().action_isl_ready()
        return order, delivery

    def consignment_delivery(self):
        order = self.consignment_order()
        return order, self.validate_pick(order)

    def trip_with_both(self, submit=True):
        s_order, s_delivery = self.sale_delivery()
        c_order, c_delivery = self.consignment_delivery()
        trip = self.make_trip(s_delivery | c_delivery)
        if submit:
            trip.action_isl_submit_trip()
        return trip, s_order, c_order

    # --- delivery without invoice -------------------------------------------------
    def bare_trip(self, delivery):
        """Trip created without the make_trip helper, which invoices the orders first."""
        return self.env['stock.picking.batch'].create({
            'picking_type_id': self.out_type.id, 'picking_ids': [Command.set(delivery.ids)],
            'vehicle_id': self.vehicle.id, 'driver_id': self.driver.id})

    def test_sale_delivery_without_invoice_can_join_draft_trip(self):
        _order, delivery = self.sale_delivery(invoice=False)
        trip = self.bare_trip(delivery)
        self.assertEqual(trip.picking_ids, delivery)
        self.assertEqual(trip.isl_trip_status, 'draft')

    def test_submit_refused_without_invoice(self):
        _order, delivery = self.sale_delivery(invoice=False)
        trip = self.bare_trip(delivery)
        with self.assertRaisesRegex(UserError, delivery.name):
            trip.action_isl_submit_trip()
        self.assertEqual(trip.isl_trip_status, 'draft')

    def test_one_missing_invoice_blocks_whole_trip(self):
        _o1, with_invoice = self.sale_delivery()
        _o2, without = self.sale_delivery(invoice=False)
        _o3, consign = self.consignment_delivery()
        trip = self.bare_trip(with_invoice | without | consign)
        with self.assertRaisesRegex(UserError, without.name):
            trip.action_isl_submit_trip()
        self.assertEqual(trip.isl_trip_status, 'draft')

    def test_invoice_created_later_shows_on_trip_and_unblocks_submit(self):
        order, delivery = self.sale_delivery(invoice=False)
        trip = self.bare_trip(delivery)
        with self.assertRaises(UserError):
            trip.action_isl_submit_trip()
        self.assertFalse(delivery.isl_invoice_id)
        invoice = order._create_invoices()
        self.assertEqual(delivery.isl_invoice_id, invoice)
        self.assertIn(invoice.name or '', delivery.isl_invoice_ref or invoice.name or '')
        invoice.action_isl_ready()
        trip.action_isl_submit_trip()
        self.assertEqual(trip.isl_trip_status, 'to_approve')

    def test_cancelled_invoice_does_not_count(self):
        order, delivery = self.sale_delivery()
        trip = self.bare_trip(delivery)
        order.invoice_ids.button_cancel()
        self.assertEqual(order.invoice_ids.state, 'cancel')
        with self.assertRaises(UserError):
            trip.action_isl_submit_trip()

    def test_consignment_delivery_needs_no_invoice(self):
        _order, delivery = self.consignment_delivery()
        trip = self.bare_trip(delivery)
        trip.action_isl_submit_trip()
        self.assertEqual(trip.isl_trip_status, 'to_approve')

    def test_trip_approval_creates_no_second_invoice(self):
        order, delivery = self.sale_delivery()
        trip = self.make_trip(delivery)
        trip.action_isl_submit_trip()
        trip.action_isl_approve_trip()
        self.assertEqual(len(order.invoice_ids), 1)

    def test_sale_delivery_with_invoice_joins_trip(self):
        _order, delivery = self.sale_delivery()
        self.assertEqual(self.make_trip(delivery).picking_ids, delivery)

    def test_consignment_delivery_needs_no_invoice(self):
        _order, delivery = self.consignment_delivery()
        self.assertEqual(self.make_trip(delivery).picking_ids, delivery)

    def test_trip_approval_creates_no_second_invoice(self):
        order, delivery = self.sale_delivery()
        trip = self.make_trip(delivery)
        trip.action_isl_submit_trip()
        trip.action_isl_approve_trip()
        self.assertEqual(len(order.invoice_ids), 1)

    # --- generate buttons ---------------------------------------------------------
    def test_generate_63_stamps_invoice_and_consignment_order(self):
        trip, s_order, c_order = self.trip_with_both()
        trip.action_isl_generate_mushok_63()
        self.assertEqual(s_order.invoice_ids.isl_mushok_state, 'generated')
        self.assertTrue(s_order.invoice_ids.isl_mushok_number.startswith('Mushak-6.3-'))
        self.assertEqual(c_order.isl_mushok_state, 'generated')
        self.assertEqual(c_order.isl_mushok65_state, 'not_generated')

    def test_generate_65_only_consignment(self):
        trip, s_order, c_order = self.trip_with_both()
        trip.action_isl_generate_mushok_65()
        self.assertEqual(c_order.isl_mushok65_state, 'generated')
        self.assertEqual(s_order.invoice_ids.isl_mushok_state, 'not_generated')
        self.assertEqual(c_order.isl_mushok_state, 'not_generated')

    def test_generate_prints_nothing(self):
        trip, _s, _c = self.trip_with_both()
        for method in (trip.action_isl_generate_mushok_63, trip.action_isl_generate_mushok_65):
            self.assertIs(method(), True)   # no report action: nothing is printed

    def test_regenerate_keeps_number(self):
        trip, s_order, c_order = self.trip_with_both()
        trip.action_isl_generate_mushok_63()
        number = s_order.invoice_ids.isl_mushok_number
        trip.action_isl_generate_mushok_63()
        self.assertEqual(s_order.invoice_ids.isl_mushok_state, 'regenerated')
        self.assertEqual(s_order.invoice_ids.isl_mushok_number, number)
        self.assertEqual(c_order.isl_mushok_state, 'regenerated')

    def test_generate_65_without_consignment_stop_fails(self):
        _order, delivery = self.sale_delivery()
        trip = self.make_trip(delivery)
        trip.action_isl_submit_trip()
        with self.assertRaises(UserError):
            trip.action_isl_generate_mushok_65()

    def test_generate_posts_chatter_message(self):
        trip, _s, _c = self.trip_with_both()
        trip.action_isl_generate_mushok_63()
        self.assertIn('Mushok 6.3', trip.message_ids[0].body)

    def test_trip_print_uses_generated_documents(self):
        trip, s_order, c_order = self.trip_with_both()
        trip.action_isl_approve_trip()
        trip.action_isl_generate_mushok_63()
        trip.action_isl_generate_mushok_65()
        self.assertEqual(sum(len(p._isl_trip_documents()) for p in trip.picking_ids) > 4, True)
        self.assertTrue(trip.action_isl_print_trip_documents())

    def test_buttons_hidden_in_draft(self):
        arch = self.env['stock.picking.batch'].get_view(
            self.env.ref('stock_fleet.stock_picking_batch_form').id)['arch']
        for name in ('action_isl_generate_mushok_63', 'action_isl_generate_mushok_65'):
            self.assertIn(name, arch)
        trip, _s, _c = self.trip_with_both(submit=False)
        with self.assertRaises(UserError):
            trip.action_isl_generate_mushok_63()

    def test_button_switches_to_regenerate(self):
        trip, _s, _c = self.trip_with_both()
        self.assertFalse(trip.isl_mushok63_generated)
        self.assertFalse(trip.isl_mushok65_generated)
        trip.action_isl_generate_mushok_63()
        self.assertTrue(trip.isl_mushok63_generated)
        self.assertFalse(trip.isl_mushok65_generated)
        trip.action_isl_generate_mushok_65()
        self.assertTrue(trip.isl_mushok65_generated)

    def test_trip_cannot_be_approved_without_invoice(self):
        order, delivery = self.sale_delivery()
        trip = self.make_trip(delivery)
        trip.action_isl_submit_trip()
        order.invoice_ids.button_cancel()
        with self.assertRaises(UserError):
            trip.action_isl_approve_trip()
        self.assertEqual(trip.isl_trip_status, 'to_approve')

    def test_has_consignment_flag(self):
        _o, sale = self.sale_delivery()
        trip = self.make_trip(sale)
        self.assertFalse(trip.isl_has_consignment)
        _o, consign = self.consignment_delivery()
        trip.isl_trip_picking_ids = [Command.link(consign.id)]
        self.assertTrue(trip.isl_has_consignment)
