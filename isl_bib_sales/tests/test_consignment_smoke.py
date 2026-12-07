from odoo.tests import tagged

from .common import BibSalesCommon


@tagged('post_install', '-at_install', 'bib', 'bib_unit')
class TestConsignment(BibSalesCommon):

    def setUp(self):
        super().setUp()
        self.consign_loc = self.env['stock.location'].create({
            'name': 'Test Consignment Partner', 'usage': 'internal',
            'location_id': self.wh.view_location_id.location_id.id})
        self.customer_cs = self._make_customer('Test CS Customer', self.dept_fmcg,
                                               isl_consignment_location_id=self.consign_loc.id)

    def test_consignment_order_number_and_destination(self):
        order = self.make_order(customer=self.customer_cs, isl_order_type='consignment')
        self.assertTrue(order.name.startswith('CO/'))
        self.confirm(order)
        moves = order.picking_ids.move_ids
        self.assertIn(self.consign_loc, moves.location_final_id | moves.location_dest_id)

    def test_consignment_mushok_on_order(self):
        order = self.confirm(self.make_order(customer=self.customer_cs, isl_order_type='consignment'))
        order.action_isl_generate_mushok()
        self.assertEqual(order.isl_mushok_state, 'generated')
        self.assertEqual(len(order._isl_mushok_63_values()['lines']), 2)


@tagged('post_install', '-at_install', 'bib', 'bib_smoke')
class TestSalesSmoke(BibSalesCommon):
    """Fresh install sanity: actions, views, menus, reports and sequences of isl_bib_sales."""

    def test_actions_and_views_load(self):
        for xmlid in ('isl_bib_sales.isl_action_trips', 'isl_bib_sales.isl_action_consignment_orders',
                      'isl_bib_sales.isl_action_product_partner_code'):
            action = self.env.ref(xmlid)
            model = self.env[action.res_model]
            for _view_id, view_type in action.views or [(False, t) for t in action.view_mode.split(',')]:
                model.get_view(view_type=view_type)
        for xmlid in ('isl_bib_sales.view_picking_form_isl_stop_details', 'isl_bib_sales.isl_trip_delivery_wizard_view_form',
                      'isl_bib_sales.isl_delivery_cancel_wizard_view_form', 'isl_bib_sales.view_picking_list_isl_trip_orders'):
            view = self.env.ref(xmlid)
            self.env[view.model].get_view(view.id, view.type)
        self.env['stock.picking.batch'].get_view(self.env.ref('stock_picking_batch.stock_picking_batch_form').id, 'form')
        self.env['account.move'].get_view(self.env.ref('account.view_move_form').id, 'form')
        self.env['sale.order'].get_view(self.env.ref('sale.view_order_form').id, 'form')

    def test_menus_exist(self):
        for xmlid in ('isl_bib_sales.isl_menu_fleet_trips', 'isl_bib_sales.isl_menu_consignment_orders'):
            self.assertTrue(self.env.ref(xmlid).action)

    def test_sequences_and_groups(self):
        Sequence = self.env['ir.sequence']
        for code in ('isl.consignment.order', 'isl.mushok.63'):
            self.assertTrue(Sequence.search([('code', '=', code)]))
        for xmlid in ('isl_bib_sales.group_isl_margin_approver', 'isl_bib_sales.group_isl_sales_operations',
                      'isl_bib_sales.group_isl_logistics_approver'):
            self.assertTrue(self.env.ref(xmlid))

    def test_reports_render_html(self):
        order = self.confirm(self.make_order())
        invoice = order._create_invoices()
        invoice.action_isl_ready()
        invoice.action_isl_generate_mushok()
        html = self.env['ir.actions.report']._render_qweb_html('isl_bib_sales.action_report_isl_mushok_63', invoice.ids)[0]
        self.assertIn(invoice.isl_mushok_number, html.decode())
        consign = self.env['ir.actions.report']._render_qweb_html(
            'isl_bib_sales.action_report_isl_consignment_invoice', order.ids)[0]
        self.assertIn(order.name, consign.decode())
