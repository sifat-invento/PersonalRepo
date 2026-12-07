from unittest.mock import patch

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import Form, tagged

from .common import BibSalesCommon


@tagged('post_install', '-at_install', 'bib', 'bib_regression')
class TestTripRegressions(BibSalesCommon):
    """One test per defect found and fixed during the trip development, so none comes back."""

    def test_delivered_stop_stays_on_trip(self):
        """Std batch detached a transfer validated alone while others were open."""
        _o1, d1 = self.ready_delivery()
        _o2, d2 = self.ready_delivery(customer=self.customer_fmcg_2)
        trip = self.start_trip(d1 | d2)
        self.record(d1, 'delivered')
        self.assertEqual(d1.batch_id, trip)

    def test_blocking_wizard_named_in_error(self):
        """A pre-validation wizard (e.g. SMS confirmation) was reported as a quantities problem."""
        _order, delivery = self.ready_delivery()
        self.start_trip(delivery)
        wizard = {'type': 'ir.actions.act_window', 'name': 'SMS', 'res_model': 'confirm.stock.sms'}
        with patch.object(type(delivery), '_pre_action_done_hook', return_value=wizard):
            with self.assertRaisesRegex(UserError, r"confirmation step is waiting \(SMS\)"):
                self.record(delivery, 'delivered')

    def test_partial_stop_stays_on_trip(self):
        """Std batch detached the original transfer when a backorder was created."""
        _o1, d1 = self.ready_delivery()
        _o2, d2 = self.ready_delivery(customer=self.customer_fmcg_2)
        trip = self.start_trip(d1 | d2)
        self.record(d1, 'partial', {self.prod_a: 5}, reason="short")
        self.assertEqual(d1.batch_id, trip)

    def test_backorder_never_cancels_remainder(self):
        """Delivery type backorder = Never would cancel the undelivered rest."""
        self.out_type.create_backorder = 'never'
        _order, delivery = self.ready_delivery()
        self.start_trip(delivery)
        self.record(delivery, 'partial', {self.prod_a: 5}, reason="short")
        self.assertEqual(delivery.backorder_ids.state, 'assigned')

    def test_start_trip_keeps_transit_route_with_dock(self):
        """stock_fleet moved the delivery back to the dock when the stop was re-attached."""
        _order, delivery = self.ready_delivery()
        trip = self.make_trip(delivery)
        trip.dock_id = self.output_loc
        trip.action_isl_submit_trip()
        trip.action_isl_approve_trip()
        trip.action_isl_start_trip()
        self.record(delivery, 'delivered')
        self.assertEqual(delivery.move_ids.location_id, self.transit_loc)

    def test_return_to_output_creates_no_stray_delivery(self):
        """Goods returned into Output used to trigger the Output -> Customer push rule."""
        order, delivery = self.ready_delivery()
        self.start_trip(delivery)
        self.record(delivery, 'not_delivered', reason="closed", attach=False)
        outgoing = order.picking_ids.filtered(lambda p: p.picking_type_code == 'outgoing')
        self.assertEqual(outgoing, delivery)

    def test_trip_not_completed_by_batch_done(self):
        """The batch becoming done (all stops delivered) used to complete the trip without End Trip."""
        _order, delivery = self.ready_delivery()
        trip = self.start_trip(delivery)
        self.record(delivery, 'delivered')
        self.assertEqual(trip.isl_trip_status, 'in_transit')

    def test_end_trip_keeps_date_when_all_not_delivered(self):
        """Trip Date (computed from stops) was cleared and the emptied batch auto-cancelled."""
        _order, delivery = self.ready_delivery()
        trip = self.start_trip(delivery)
        date = trip.scheduled_date
        self.record(delivery, 'not_delivered', reason="closed", attach=False)
        trip.action_isl_end_trip()
        self.assertEqual(trip.isl_trip_status, 'completed')
        self.assertEqual(trip.scheduled_date, date)
        self.assertFalse(trip.picking_ids)

    def test_stop_cannot_be_stolen_from_active_trip(self):
        """Creating a new trip with a stop of an In Transit trip emptied and cancelled that trip."""
        _order, delivery = self.ready_delivery()
        self.start_trip(delivery)
        other = self.make_trip(self.env['stock.picking'])
        with self.assertRaises(UserError):
            delivery.write({'batch_id': other.id})

    def test_delivered_stop_cannot_join_trip(self):
        _order, delivery = self.ready_delivery()
        trip = self.start_trip(delivery)
        self.record(delivery, 'delivered')
        trip.action_isl_end_trip()
        with self.assertRaises(UserError):
            self.make_trip(delivery)

    def test_outdated_mushok_not_printed_with_trip(self):
        order, delivery = self.ready_delivery()
        trip = self.make_trip(delivery)
        trip.action_isl_submit_trip()
        trip.action_isl_approve_trip()
        invoice = order.invoice_ids
        invoice.action_isl_generate_mushok()
        reports = [r for r, _x in delivery._isl_trip_documents()]
        self.assertIn('isl_bib_sales.action_report_isl_mushok_63', reports)
        line = invoice.invoice_line_ids[0]
        invoice.write({'invoice_line_ids': [Command.update(line.id, {'quantity': 1})]})
        reports = [r for r, _x in delivery._isl_trip_documents()]
        self.assertNotIn('isl_bib_sales.action_report_isl_mushok_63', reports)

    def test_delivery_popup_saves_lines_from_the_form(self):
        """Read-only line fields were not sent by the browser: 'Missing required value for Move'."""
        _order, delivery = self.ready_delivery()
        self.start_trip(delivery)
        form = Form(self.env['isl.trip.delivery.wizard'].with_context(default_picking_id=delivery.id),
                    view='isl_bib_sales.isl_trip_delivery_wizard_view_form')
        form.outcome = 'partial'
        form.reason = 'short'
        form.attachment_ids.add(self.attachment())
        with form.line_ids.edit(0) as line:
            line.delivered_qty = line.ordered_qty - 1
        wizard = form.save()
        self.assertTrue(all(wizard.line_ids.mapped('move_id')))
        self.assertTrue(all(wizard.line_ids.mapped('ordered_qty')))
        wizard.action_confirm()
        self.assertEqual(delivery.isl_delivery_status, 'partial')

    def test_invoice_ready_label_not_draft(self):
        """Trip line showed 'Draft Invoice ...' for a Ready invoice."""
        order, delivery = self.ready_delivery()
        trip = self.make_trip(delivery)
        trip.action_isl_submit_trip()
        trip.action_isl_approve_trip()
        self.assertTrue(delivery.isl_invoice_ref.startswith(order.invoice_ids.name))
