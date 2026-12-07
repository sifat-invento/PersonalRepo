from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import BibSalesCommon


@tagged('post_install', '-at_install', 'bib', 'bib_e2e')
class TestConsignmentTrip(BibSalesCommon):
    """Sales BRD 5.8 / 5.6: consignment deliveries travel on trips; the partner's acceptance drives the
    Consignment Invoice (Accepted Qty); nothing is invoiced financially."""

    def setUp(self):
        super().setUp()
        self.consign_loc = self.env['stock.location'].create({
            'name': 'Test Consignment Shop', 'usage': 'internal',
            'location_id': self.wh.view_location_id.location_id.id})
        self.partner = self._make_customer('Test Consignment Partner', self.dept_fmcg,
                                           isl_consignment_location_id=self.consign_loc.id)

    def _consignment_delivery(self):
        order = self.confirm(self.make_order(customer=self.partner, isl_order_type='consignment'))
        delivery = self.validate_pick(order)
        self.assertEqual(delivery.location_dest_id, self.consign_loc)
        return order, delivery

    def _line(self, order, product):
        return order.order_line.filtered(lambda l: l.product_id == product)

    def test_consignment_delivery_goes_on_trip(self):
        _order, delivery = self._consignment_delivery()
        self.assertTrue(delivery._isl_is_consignment_delivery())
        trip = self.start_trip(delivery)
        self.assertEqual(delivery.batch_id, trip)
        self.assertEqual(delivery.location_id, self.transit_loc)

    def test_consignment_delivery_not_validated_by_hand(self):
        _order, delivery = self._consignment_delivery()
        with self.assertRaises(UserError):
            delivery.button_validate()

    def test_approve_creates_no_financial_invoice(self):
        order, delivery = self._consignment_delivery()
        trip = self.make_trip(delivery)
        trip.action_isl_submit_trip()
        trip.action_isl_approve_trip()
        self.assertFalse(order.invoice_ids)
        reports = [r for r, _x in delivery._isl_trip_documents()]
        self.assertIn('isl_bib_sales.action_report_isl_consignment_invoice', reports)

    def test_fully_accepted(self):
        order, delivery = self._consignment_delivery()
        trip = self.start_trip(delivery)
        self.record(delivery, 'delivered')
        self.assertEqual(delivery.state, 'done')
        self.assertEqual(self.qty_at(self.prod_a, self.consign_loc), 10)
        self.assertEqual(self._line(order, self.prod_a).isl_accepted_qty, 10)
        self.assertFalse(any(order.order_line.mapped('qty_delivered')), "consignment placement is not a sale")
        trip.action_isl_end_trip()
        self.assertEqual(trip.isl_trip_status, 'completed')

    def test_partially_accepted(self):
        order, delivery = self._consignment_delivery()
        trip = self.start_trip(delivery)
        self.record(delivery, 'partial', {self.prod_a: 7}, reason="partner shelf full")
        self.assertEqual(self.qty_at(self.prod_a, self.consign_loc), 7)
        self.assertEqual(self._line(order, self.prod_a).isl_accepted_qty, 7)
        self.assertEqual(self._line(order, self.prod_b).isl_accepted_qty, 4)
        remainder = delivery.backorder_ids
        self.assertEqual(remainder.location_id, self.output_loc)
        self.assertEqual(remainder.location_dest_id, self.consign_loc)
        self.assertEqual(self.qty_at(self.prod_a, self.transit_loc), 0)
        trip.action_isl_end_trip()
        self.assertIn(remainder, trip.isl_undelivered_picking_ids)
        # the rest goes on the next trip and is accepted
        trip2 = self.start_trip(remainder, vehicle=self.vehicle_2)
        self.record(remainder, 'delivered')
        trip2.action_isl_end_trip()
        self.assertEqual(self._line(order, self.prod_a).isl_accepted_qty, 10)
        self.assertEqual(self.qty_at(self.prod_a, self.consign_loc), 10)

    def test_not_accepted(self):
        order, delivery = self._consignment_delivery()
        trip = self.start_trip(delivery)
        self.record(delivery, 'not_delivered', reason="partner refused", attach=False)
        self.assertEqual(delivery.location_id, self.output_loc)
        self.assertEqual(self.qty_at(self.prod_a, self.consign_loc), 0)
        self.assertFalse(any(order.order_line.mapped('isl_accepted_qty')))
        trip.action_isl_end_trip()
        self.assertIn(delivery, trip.isl_undelivered_picking_ids)

    def test_mixed_trip_customer_and_consignment(self):
        _o1, customer_delivery = self.ready_delivery()
        order_c, consignment_delivery = self._consignment_delivery()
        trip = self.start_trip(customer_delivery | consignment_delivery)
        self.record(customer_delivery, 'delivered')
        self.record(consignment_delivery, 'delivered')
        trip.action_isl_end_trip()
        self.assertEqual(trip.isl_trip_status, 'completed')
        self.assertEqual(self._line(order_c, self.prod_b).isl_accepted_qty, 4)
        self.assertEqual(trip.isl_delivery_count, 2)

    def test_consignment_invoice_prints_accepted_quantity(self):
        order, delivery = self._consignment_delivery()
        self.start_trip(delivery)
        self.record(delivery, 'partial', {self.prod_a: 6}, reason="short")
        html = self.env['ir.actions.report']._render_qweb_html(
            'isl_bib_sales.action_report_isl_consignment_invoice', order.ids)[0].decode()
        self.assertIn(order.name, html)
        self.assertEqual(self._line(order, self.prod_a).isl_accepted_qty, 6)

    def test_month_end_partner_sales_no_trip(self):
        """Partner reports its sales: a normal Sales Order ships from the Consignment Location to the
        customer in one step, validated by hand (no trip), and is invoiced."""
        order, delivery = self._consignment_delivery()
        trip = self.start_trip(delivery)
        self.record(delivery, 'delivered')
        trip.action_isl_end_trip()
        self.assertEqual(self.qty_at(self.prod_a, self.consign_loc), 10)
        sale = self.confirm(self.make_order(customer=self.partner, lines=[(self.prod_a, 6)]))
        partner_delivery = sale.picking_ids
        self.assertEqual(len(partner_delivery), 1, "one step: no Pick, no Transit")
        self.assertEqual(partner_delivery.location_id, self.consign_loc)
        self.assertEqual(partner_delivery.location_dest_id.usage, 'customer')
        self.assertFalse(partner_delivery._isl_is_customer_delivery(), "not a trip delivery")
        with self.assertRaises(UserError):
            self.make_trip(partner_delivery)
        partner_delivery.action_assign()
        partner_delivery.move_ids.picked = True
        partner_delivery.button_validate()
        self.assertEqual(partner_delivery.state, 'done')
        self.assertEqual(self.qty_at(self.prod_a, self.consign_loc), 4)
        self.assertEqual(sale.order_line.qty_delivered, 6)
        invoice = sale._create_invoices()
        self.assertEqual(invoice.invoice_line_ids.quantity, 6)
        self.assertFalse(order.invoice_ids, "the consignment order itself is never invoiced")
