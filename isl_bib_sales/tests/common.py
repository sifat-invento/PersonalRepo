import base64
from itertools import count

from odoo import Command
from odoo.tests import TransactionCase


# Customer PO Reference is unique per sale order: each test order gets its own number.
PO_REFS = ('PO-TEST-%d' % n for n in count(1))


class BibSalesCommon(TransactionCase):
    """Shared BestinBrands fixture: a 2-step warehouse with its trip transit configuration, customers per
    department, products with stock, a vehicle and a driver. Flows run as the admin user (who is in the
    Margin Approver, Sales Operations and Logistics Approver groups)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(user=cls.env.ref('base.user_admin'), context=dict(cls.env.context, tracking_disable=True))
        env = cls.env
        cls.company = env.company

        # Warehouse: 2-step delivery (Pick Stock -> Output, Delivery Output -> Customer) + trip transit setup
        cls.wh = env['stock.warehouse'].search([('company_id', '=', cls.company.id)], limit=1)
        cls.wh.delivery_steps = 'pick_ship'
        cls.stock_loc = cls.wh.lot_stock_id
        cls.output_loc = cls.wh.wh_output_stock_loc_id
        cls.transit_loc = env['stock.location'].create({
            'name': 'In Transit', 'location_id': cls.wh.view_location_id.id,
            'usage': 'transit', 'company_id': cls.company.id})
        Type = env['stock.picking.type']
        cls.transit_type = Type.create({
            'name': 'Transit', 'code': 'internal', 'sequence_code': 'TRN', 'warehouse_id': cls.wh.id,
            'default_location_src_id': cls.output_loc.id, 'default_location_dest_id': cls.transit_loc.id})
        cls.transit_return_type = Type.create({
            'name': 'Transit Return', 'code': 'internal', 'sequence_code': 'TRR', 'warehouse_id': cls.wh.id,
            'default_location_src_id': cls.transit_loc.id, 'default_location_dest_id': cls.output_loc.id,
            'return_picking_type_id': cls.transit_type.id})
        cls.transit_type.return_picking_type_id = cls.transit_return_type
        cls.rts_type = Type.create({
            'name': 'Return to Stock', 'code': 'internal', 'sequence_code': 'RTS', 'warehouse_id': cls.wh.id,
            'default_location_src_id': cls.output_loc.id, 'default_location_dest_id': cls.stock_loc.id,
            'return_picking_type_id': cls.wh.pick_type_id.id})
        cls.wh.pick_type_id.return_picking_type_id = cls.rts_type
        cls.out_type = cls.wh.out_type_id

        # Masters
        cls.vat15 = env['account.tax'].search([
            ('company_id', '=', cls.company.id), ('type_tax_use', '=', 'sale'),
            ('amount_type', '=', 'percent'), ('amount', '=', 15)], limit=1) or env['account.tax'].create({
                'name': 'VAT 15%', 'amount': 15, 'amount_type': 'percent', 'type_tax_use': 'sale',
                'company_id': cls.company.id})
        cls.term = env.ref('account.account_payment_term_30days')
        cls.dept_ns = env['hr.department'].create({'name': 'Test National Sales', 'isl_margin_review': True})
        cls.dept_fmcg = env['hr.department'].create({'name': 'Test FMCG'})
        cls.group_a = env['isl.partner.group'].create({
            'name': 'Test Group A', 'code': 'TGA', 'street': 'Road 1', 'city': 'Dhaka',
            'country_id': env.ref('base.bd').id, 'bin': 'BIN-TGA', 'sale_tax_id': cls.vat15.id})
        cls.cust_group = env['isl.customer.group'].create({'name': 'Test Retail'})
        cls.customer_fmcg = cls._make_customer('Test FMCG Customer', cls.dept_fmcg)
        cls.customer_fmcg_2 = cls._make_customer('Test FMCG Customer 2', cls.dept_fmcg)
        cls.customer_ns = cls._make_customer('Test NS Customer', cls.dept_ns)

        # Products (invoiced on ordered quantities, as configured for BIB)
        Product = env['product.product']
        cls.tester_type = env['isl.product.classification'].create({
            'name': 'Test Tester', 'classification_type': 'item_type', 'isl_is_tester': True})
        cls.prod_a = Product.create({'name': 'Test Pasta', 'default_code': 'T-PASTA', 'is_storable': True,
                                     'list_price': 100.0, 'standard_price': 60.0, 'invoice_policy': 'order'})
        cls.prod_b = Product.create({'name': 'Test Lipstick', 'default_code': 'T-LIP', 'is_storable': True,
                                     'list_price': 300.0, 'standard_price': 150.0, 'invoice_policy': 'order'})
        cls.prod_tester = Product.create({'name': 'Test Tester EDP', 'default_code': 'T-TESTER', 'is_storable': True,
                                          'list_price': 0.0, 'standard_price': 0.0, 'invoice_policy': 'order',
                                          'isl_item_type_id': cls.tester_type.id})
        for product in (cls.prod_a, cls.prod_b, cls.prod_tester):
            env['stock.quant']._update_available_quantity(product, cls.stock_loc, 1000)

        # Vehicle and driver
        brand = env['fleet.vehicle.model.brand'].create({'name': 'Test Tata'})
        model = env['fleet.vehicle.model'].create({'name': 'Test Pickup', 'brand_id': brand.id})
        cls.vehicle = env['fleet.vehicle'].create({'model_id': model.id, 'license_plate': 'TEST-1'})
        cls.vehicle_2 = env['fleet.vehicle'].create({'model_id': model.id, 'license_plate': 'TEST-2'})
        cls.driver = env['res.partner'].create({'name': 'Test Driver', 'phone': '+8801700000009'})

    # ------------------------------------------------------------------
    @classmethod
    def _make_customer(cls, name, department, **vals):
        return cls.env['res.partner'].create(dict({
            'name': name, 'is_company': True, 'customer_rank': 1,
            'street': 'Shop 1', 'phone': '+8801711111111', 'email': '%s@example.com' % name.replace(' ', '').lower(),
            'isl_customer_department_id': department.id, 'isl_customer_group_id': cls.cust_group.id,
            'isl_partner_group_id': cls.group_a.id, 'property_payment_term_id': cls.term.id,
        }, **vals))

    def make_order(self, customer=None, lines=None, **vals):
        customer = customer or self.customer_fmcg
        lines = lines or [(self.prod_a, 10), (self.prod_b, 4)]
        return self.env['sale.order'].create(dict({
            'partner_id': customer.id, 'warehouse_id': self.wh.id, 'payment_term_id': self.term.id,
            'client_order_ref': next(PO_REFS),
            'order_line': [Command.create({'product_id': p.id, 'product_uom_qty': q}) for p, q in lines],
        }, **vals))

    def confirm(self, order):
        """Standard BIB path: Submit (-> margin review for NS) -> Approve -> Confirm by Sales Operations."""
        order.action_isl_submit()
        if order.isl_req_state == 'in_review':
            order.action_isl_approve_margin()
        order.action_confirm()
        return order

    def validate_pick(self, order):
        pick = order.picking_ids.filtered(lambda p: p.picking_type_id == self.wh.pick_type_id and p.state != 'done')
        pick.action_assign()
        pick.move_ids.picked = True
        pick.button_validate()
        self.assertEqual(pick.state, 'done')
        return order.picking_ids.filtered(lambda p: p.picking_type_code == 'outgoing' and p.state not in ('done', 'cancel'))

    def ready_delivery(self, **order_vals):
        order = self.confirm(self.make_order(**order_vals))
        return order, self.validate_pick(order)

    def make_trip(self, deliveries, vehicle=None):
        # a Sales Order delivery joins a trip only with its invoice
        for order in deliveries.sale_id.filtered(lambda o: o.isl_order_type == 'sale' and not o.invoice_ids):
            order._create_invoices().action_isl_ready()
        return self.env['stock.picking.batch'].create({
            'picking_type_id': self.out_type.id, 'picking_ids': [Command.set(deliveries.ids)],
            'vehicle_id': (vehicle or self.vehicle).id, 'driver_id': self.driver.id})

    def start_trip(self, deliveries, vehicle=None):
        trip = self.make_trip(deliveries, vehicle)
        trip.action_isl_submit_trip()
        trip.action_isl_approve_trip()
        trip.action_isl_start_trip()
        return trip

    def attachment(self, name='pod.pdf'):
        return self.env['ir.attachment'].create({'name': name, 'datas': base64.b64encode(b'%PDF-1.4 test')})

    def record(self, delivery, outcome, quantities=None, reason=None, attach=True):
        """Record Delivery popup: outcome + (partial) delivered quantity per product + reason + documents."""
        wizard = self.env['isl.trip.delivery.wizard'].with_context(default_picking_id=delivery.id).create({
            'outcome': outcome, 'reason': reason,
            'attachment_ids': [Command.link(self.attachment().id)] if attach else [],
        })
        for line in wizard.line_ids:
            if outcome == 'delivered':
                line.delivered_qty = line.ordered_qty
            elif outcome == 'not_delivered':
                line.delivered_qty = 0.0
            elif quantities and line.product_id in quantities:
                line.delivered_qty = quantities[line.product_id]
        wizard.action_confirm()
        return wizard

    def qty_at(self, product, location):
        return product.with_context(location=location.id).qty_available
