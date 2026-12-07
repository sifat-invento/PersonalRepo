from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import BibSalesCommon

REPORT_63 = 'isl_bib_sales.action_report_isl_mushok_63_consignment'
REPORT_65 = 'isl_bib_sales.action_report_isl_mushok_65'


class ConsignmentMushokCommon(BibSalesCommon):

    def setUp(self):
        super().setUp()
        self.consign_loc = self.env['stock.location'].create({
            'name': 'Test Consignment Counter', 'usage': 'internal',
            'location_id': self.wh.view_location_id.location_id.id})
        self.partner = self._make_customer('Test Consignment Mall', self.dept_fmcg,
                                           isl_consignment_location_id=self.consign_loc.id)

    def consignment_order(self):
        return self.confirm(self.make_order(customer=self.partner, isl_order_type='consignment'))


@tagged('post_install', '-at_install', 'bib', 'bib_unit')
class TestConsignmentMushok65(ConsignmentMushokCommon):
    """Sales BRD SAL-BR-052 / SAL-OP-001: Finance has not chosen between Mushok 6.3 and Mushok 6.5 (transfer
    challan) for a consignment order, so both are issued from it, each with its own number and status."""

    def test_generate_gives_65_number(self):
        order = self.consignment_order()
        order.action_isl_generate_mushok_65()
        self.assertEqual(order.isl_mushok65_state, 'generated')
        self.assertTrue(order.isl_mushok65_number.startswith('Mushak-6.5-'))
        self.assertTrue(order.isl_mushok65_issue_datetime)
        self.assertEqual(order.isl_mushok65_user_id, self.env.user)

    def test_generate_prints_65(self):
        action = self.consignment_order().with_context(discard_logo_check=True).action_isl_generate_mushok_65()
        self.assertEqual(action['report_name'], 'isl_bib_sales.report_isl_mushok_65')

    def test_regenerate_keeps_number(self):
        order = self.consignment_order()
        order.action_isl_generate_mushok_65()
        number = order.isl_mushok65_number
        order.action_isl_generate_mushok_65()
        self.assertEqual(order.isl_mushok65_state, 'regenerated')
        self.assertEqual(order.isl_mushok65_number, number)

    def test_63_and_65_independent(self):
        order = self.consignment_order()
        order.action_isl_generate_mushok_65()
        self.assertEqual(order.isl_mushok_state, 'not_generated')
        self.assertFalse(order.isl_mushok_number)
        order.action_isl_generate_mushok()
        self.assertTrue(order.isl_mushok_number.startswith('Mushak-6.3-'))
        self.assertEqual(order.isl_mushok65_state, 'generated')
        action = order.with_context(discard_logo_check=True).action_isl_generate_mushok()
        self.assertEqual(action['report_name'], 'isl_bib_sales.report_isl_mushok_63_consignment')

    def test_not_for_sales_order_or_unconfirmed(self):
        with self.assertRaises(UserError):
            self.confirm(self.make_order()).action_isl_generate_mushok_65()
        with self.assertRaises(UserError):
            self.make_order(customer=self.partner, isl_order_type='consignment').action_isl_generate_mushok_65()

    def test_invoice_keeps_63(self):
        order = self.confirm(self.make_order())
        invoice = order._create_invoices()
        invoice.action_isl_ready()
        invoice.action_isl_generate_mushok()
        self.assertTrue(invoice.isl_mushok_number.startswith('Mushak-6.3-'))

    def test_65_values(self):
        order = self.consignment_order()
        order.action_isl_generate_mushok()
        order.action_isl_generate_mushok_65()
        m = order._isl_mushok_65_values()
        self.assertEqual(m['number'], order.isl_mushok65_number)
        self.assertEqual(m['sender_name'], self.wh.name)
        self.assertIn(self.consign_loc.name, m['receiver_name'])
        self.assertIn(self.partner.name, m['receiver_name'])
        self.assertIn('Shop 1', m['receiver_address'])
        self.assertTrue(m['issue_date'] and m['issue_time'])
        self.assertEqual(len(m['lines']), 2)
        self.assertEqual(m['subtotal'], 'TK {:,.2f}'.format(order.amount_untaxed))
        self.assertEqual(m['vat'], 'TK {:,.2f}'.format(order.amount_tax))


@tagged('post_install', '-at_install', 'bib', 'bib_e2e')
class TestConsignmentMushok65Trip(ConsignmentMushokCommon):
    """The trip prints the consignment order's Mushok 6.3 and Mushok 6.5 with the stop's documents."""

    def test_trip_prints_65_with_vehicle(self):
        order = self.consignment_order()
        delivery = self.validate_pick(order)
        trip = self.make_trip(delivery)
        trip.action_isl_submit_trip()
        trip.action_isl_approve_trip()
        reports = [r for r, _x in delivery._isl_trip_documents()]
        self.assertNotIn(REPORT_65, reports)

        order.action_isl_generate_mushok_65()
        self.assertEqual(delivery.isl_mushok65_state, 'generated')
        reports = [r for r, _x in delivery._isl_trip_documents()]
        self.assertIn(REPORT_65, reports)
        self.assertNotIn(REPORT_63, reports)
        self.assertIn('TEST-1', order._isl_mushok_65_values()['vehicle'])

        order.action_isl_generate_mushok()
        self.assertEqual(delivery.isl_mushok_state, 'generated')
        reports = [r for r, _x in delivery._isl_trip_documents()]
        self.assertEqual(reports[-2:], [REPORT_63, REPORT_65])

        delivery.action_isl_print_trip_documents()
        body = delivery.message_ids[0].body
        self.assertIn('Mushok 6.3 %s' % order.isl_mushok_number, body)
        self.assertIn('Mushok 6.5 %s' % order.isl_mushok65_number, body)
        self.assertTrue(trip.action_isl_print_trip_documents())


@tagged('post_install', '-at_install', 'bib', 'bib_smoke')
class TestConsignmentMushok65Smoke(ConsignmentMushokCommon):

    def test_sequence_and_report_render(self):
        self.assertTrue(self.env['ir.sequence'].search([('code', '=', 'isl.mushok.65')]))
        order = self.consignment_order()
        order.action_isl_generate_mushok_65()
        html = self.env['ir.actions.report']._render_qweb_html(REPORT_65, order.ids)[0].decode()
        self.assertIn(order.isl_mushok65_number, html)
        self.assertIn('মূসক-৬.৫', html)
        self.assertIn(self.consign_loc.name, html)
        order.action_isl_generate_mushok()
        html = self.env['ir.actions.report']._render_qweb_html(REPORT_63, order.ids)[0].decode()
        self.assertIn(order.isl_mushok_number, html)
