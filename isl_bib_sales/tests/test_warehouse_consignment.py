from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import PO_REFS, BibSalesCommon


@tagged('post_install', '-at_install', 'bib', 'bib_unit')
class TestWarehouseConsignment(BibSalesCommon):
    """Sales Order to a customer holding a consignment location: warehouse and stock follow that
    location's warehouse. Consignment Warehouse flag lifts the trip-only validation. Clear trip errors."""

    def setUp(self):
        super().setUp()
        self.cs_wh = self.env['stock.warehouse'].create({'name': 'Test CS Warehouse', 'code': 'TCS'})
        self.cs_loc = self.cs_wh.lot_stock_id
        # a new warehouse comes with Automatic Batches on its delivery type; BIB keeps it off (trips are by hand)
        self.cs_wh.out_type_id.auto_batch = False
        self.customer_cs = self._make_customer(
            'Test CS Shop', self.dept_fmcg, isl_consignment_location_id=self.cs_loc.id)
        for product in (self.prod_a, self.prod_b):
            self.env['stock.quant']._update_available_quantity(product, self.cs_loc, 50)

    def _new_order(self, customer, order_type='sale'):
        """Order built like the form: only the customer (and type) given, the warehouse is computed."""
        return self.env['sale.order'].create({
            'partner_id': customer.id, 'isl_order_type': order_type, 'payment_term_id': self.term.id,
            'client_order_ref': next(PO_REFS),
            'order_line': [Command.create({'product_id': self.prod_a.id, 'product_uom_qty': 10})]})

    # -- 1. Sales Order warehouse / stock follow the consignment location -------------------------
    def test_sale_order_takes_warehouse_of_consignment_location(self):
        order = self._new_order(self.customer_cs)
        self.assertEqual(order.warehouse_id, self.cs_wh)

    def test_customer_without_consignment_location_keeps_default_warehouse(self):
        order = self._new_order(self.customer_fmcg)
        self.assertNotEqual(order.warehouse_id, self.cs_wh)

    def test_consignment_order_keeps_default_warehouse(self):
        order = self._new_order(self.customer_cs, 'consignment')
        self.assertNotEqual(order.warehouse_id, self.cs_wh)

    def test_changing_customer_updates_warehouse(self):
        order = self._new_order(self.customer_fmcg)
        order.partner_id = self.customer_cs
        self.assertEqual(order.warehouse_id, self.cs_wh)
        order.partner_id = self.customer_fmcg
        self.assertNotEqual(order.warehouse_id, self.cs_wh)

    def test_stock_is_read_from_the_consignment_warehouse(self):
        order = self._new_order(self.customer_cs)
        line = order.order_line
        self.assertEqual(line.isl_available_qty, 50)  # Tongi stock (1000) is not used
        line.product_uom_qty = 60
        with self.assertRaises(UserError):
            order.action_isl_submit()

    def test_sale_order_confirms_and_delivers_from_consignment_warehouse(self):
        order = self.confirm(self._new_order(self.customer_cs))
        self.assertEqual(order.warehouse_id, self.cs_wh)
        self.assertEqual(order.picking_ids.picking_type_id.warehouse_id, self.cs_wh)
        self.assertEqual(order.picking_ids.location_id, self.cs_loc)

    # -- 4. Consignment Warehouse flag ------------------------------------------------------------
    def test_flag_defaults_to_false(self):
        self.assertFalse(self.cs_wh.isl_consignment)
        self.assertFalse(self.wh.isl_consignment)

    def test_delivery_validation_blocked_by_default(self):
        order = self.confirm(self._new_order(self.customer_cs))
        delivery = order.picking_ids
        delivery.action_assign()
        with self.assertRaisesRegex(UserError, "delivered through a trip"):
            delivery.button_validate()

    def test_delivery_validates_manually_when_warehouse_is_consignment(self):
        self.cs_wh.isl_consignment = True
        order = self.confirm(self._new_order(self.customer_cs))
        delivery = order.picking_ids
        delivery.action_assign()
        delivery.move_ids.picked = True
        delivery.with_context(skip_sms=True, skip_backorder=True).button_validate()
        self.assertEqual(delivery.state, 'done')

    def test_consignment_order_still_needs_trip_in_consignment_warehouse(self):
        self.cs_wh.isl_consignment = True
        order = self.confirm(self.env['sale.order'].create({
            'partner_id': self.customer_cs.id, 'isl_order_type': 'consignment', 'warehouse_id': self.cs_wh.id,
            'payment_term_id': self.term.id, 'client_order_ref': next(PO_REFS),
            'order_line': [Command.create({'product_id': self.prod_a.id, 'product_uom_qty': 10})]}))
        delivery = order.picking_ids.filtered(lambda p: p.picking_type_code == 'outgoing')
        self.assertTrue(delivery)
        delivery.action_assign()
        with self.assertRaisesRegex(UserError, "delivered through a trip"):
            delivery.button_validate()

    def test_customer_without_consignment_location_still_needs_trip(self):
        self.cs_wh.isl_consignment = True
        order = self.confirm(self.make_order(customer=self.customer_fmcg, warehouse_id=self.cs_wh.id))
        delivery = order.picking_ids.filtered(lambda p: p.picking_type_code == 'outgoing')
        self.assertTrue(delivery)
        delivery.action_assign()
        with self.assertRaisesRegex(UserError, "delivered through a trip"):
            delivery.button_validate()

    def test_flag_does_not_free_other_warehouses(self):
        self.cs_wh.isl_consignment = True
        _order, delivery = self.ready_delivery()
        with self.assertRaisesRegex(UserError, "delivered through a trip"):
            delivery.button_validate()

    # -- Clear error messages ---------------------------------------------------------------------
    def test_trip_confirm_error_explains_approval(self):
        _order, delivery = self.ready_delivery()
        trip = self.make_trip(delivery)
        with self.assertRaisesRegex(UserError, "Submit to Logistics"):
            trip.action_confirm()

    def test_auto_batch_error_names_operation_type_setting(self):
        self.cs_wh.out_type_id.write({'auto_batch': True, 'batch_group_by_partner': True})
        order = self._new_order(self.customer_cs)
        order.action_isl_submit()
        with self.assertRaisesRegex(UserError, "Automatic Batches is turned on"):
            order.action_confirm()
