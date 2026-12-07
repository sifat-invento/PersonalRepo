from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import Form, tagged

from .common import BibSalesCommon


@tagged('post_install', '-at_install', 'bib', 'bib_e2e')
class TestTripOperationTypes(BibSalesCommon):
    """A trip carries deliveries of several operation types (several warehouses, sales and consignment)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.wh2 = env['stock.warehouse'].create({
            'name': 'Test Second Warehouse', 'code': 'TW2', 'company_id': cls.company.id})
        cls.wh2.delivery_steps = 'pick_ship'
        transit2 = env['stock.location'].create({
            'name': 'In Transit 2', 'location_id': cls.wh2.view_location_id.id,
            'usage': 'transit', 'company_id': cls.company.id})
        cls.transit_loc_2 = transit2
        env['stock.picking.type'].create({
            'name': 'Transit 2', 'code': 'internal', 'sequence_code': 'TRN2', 'warehouse_id': cls.wh2.id,
            'default_location_src_id': cls.wh2.wh_output_stock_loc_id.id, 'default_location_dest_id': transit2.id})
        cls.out_type_2 = cls.wh2.out_type_id
        cls.out_type_2.auto_batch = False
        for product in (cls.prod_a, cls.prod_b):
            env['stock.quant']._update_available_quantity(product, cls.wh2.lot_stock_id, 1000)
        consign_loc = env['stock.location'].create({
            'name': 'Test Consignment Shop', 'usage': 'internal',
            'location_id': cls.wh.view_location_id.location_id.id})
        cls.consignee = cls._make_customer('Test Consignment Partner', cls.dept_fmcg,
                                           isl_consignment_location_id=consign_loc.id)

    def _delivery(self, warehouse, **vals):
        order = self.confirm(self.make_order(warehouse_id=warehouse.id, **vals))
        pick = order.picking_ids.filtered(lambda p: p.picking_type_id == warehouse.pick_type_id)
        pick.action_assign()
        pick.move_ids.picked = True
        pick.button_validate()
        delivery = order.picking_ids.filtered(lambda p: p.picking_type_code == 'outgoing' and p.state != 'done')
        if order.isl_order_type == 'sale':
            order._create_invoices().action_isl_ready()
        return delivery

    def _trip(self, types, deliveries):
        return self.env['stock.picking.batch'].create({
            'isl_picking_type_ids': [Command.set(types.ids)], 'picking_ids': [Command.set(deliveries.ids)],
            'vehicle_id': self.vehicle.id, 'driver_id': self.driver.id})

    def test_trip_with_deliveries_of_two_warehouses_and_consignment(self):
        sale_wh2 = self._delivery(self.wh2)
        consignment_wh1 = self._delivery(self.wh, customer=self.consignee, isl_order_type='consignment')
        trip = self._trip(self.out_type | self.out_type_2, sale_wh2 | consignment_wh1)
        self.assertEqual(trip.picking_type_id, self.out_type)
        self.assertEqual(trip.picking_ids, sale_wh2 | consignment_wh1)
        self.assertFalse(trip.dock_id)
        trip.action_isl_submit_trip()
        trip.action_isl_approve_trip()
        trip.action_isl_start_trip()
        self.assertEqual(trip.isl_trip_status, 'in_transit')
        # each delivery leaves from its own warehouse's In Transit location
        self.assertEqual(sale_wh2.location_id, self.transit_loc_2)
        self.assertEqual(consignment_wh1.location_id, self.transit_loc)
        self.assertEqual(trip.isl_has_consignment, True)

    def test_type_outside_the_selection_is_refused(self):
        sale_wh2 = self._delivery(self.wh2)
        trip = self._trip(self.out_type, self.env['stock.picking'])
        with self.assertRaises(UserError):
            sale_wh2.write({'batch_id': trip.id})

    def test_existing_trip_gets_its_operation_type(self):
        trip = self.env['stock.picking.batch'].create({'picking_type_id': self.out_type.id})
        self.assertEqual(trip.isl_picking_type_ids, self.out_type)

    def test_main_type_follows_the_selection_in_the_form(self):
        with Form(self.env['stock.picking.batch'], view='stock_picking_batch.stock_picking_batch_form') as form:
            form.isl_picking_type_ids.add(self.out_type_2)
            form.isl_picking_type_ids.add(self.out_type)
            self.assertEqual(form.picking_type_id, self.out_type_2)
            form.scheduled_date = '2026-12-01 09:00:00'
            form.vehicle_id = self.vehicle
            form.driver_id = self.driver
        form.record.isl_picking_type_ids = [Command.unlink(self.out_type_2.id)]
        self.assertEqual(form.record.picking_type_id, self.out_type)

    def test_operation_types_must_be_of_one_kind(self):
        with self.assertRaises(UserError):
            self.env['stock.picking.batch'].create({
                'isl_picking_type_ids': [Command.set((self.out_type | self.wh.in_type_id).ids)]})

    def test_add_to_new_batch_wizard_with_deliveries_of_two_warehouses(self):
        deliveries = self._delivery(self.wh2) | self._delivery(self.wh)
        wizard = self.env['stock.picking.to.batch'].with_context(active_ids=deliveries.ids).create(
            {'mode': 'new', 'is_create_draft': True})
        wizard.attach_pickings()
        trip = deliveries.batch_id
        self.assertEqual(len(trip), 1)
        self.assertEqual(trip.isl_picking_type_ids, self.out_type | self.out_type_2)

    # ---------------------------------------------------------------- docks
    def _docks(self):
        """A dock under each warehouse's Output (the operation types' dock)."""
        Location = self.env['stock.location']
        self.out_type.dock_ids = self.wh.wh_output_stock_loc_id
        self.out_type_2.dock_ids = self.wh2.wh_output_stock_loc_id
        dock_1 = Location.create({'name': 'Dock 1', 'location_id': self.wh.wh_output_stock_loc_id.id})
        dock_2 = Location.create({'name': 'Dock 2', 'location_id': self.wh2.wh_output_stock_loc_id.id})
        return dock_1, dock_2

    def test_docks_offered_are_those_of_the_operation_types(self):
        self._docks()
        trip = self._trip(self.out_type | self.out_type_2, self.env['stock.picking'])
        self.assertEqual(trip.isl_allowed_dock_ids, self.wh.wh_output_stock_loc_id | self.wh2.wh_output_stock_loc_id)

    def test_each_delivery_leaves_from_the_dock_of_its_operation_type(self):
        dock_1, dock_2 = self._docks()
        delivery_1, delivery_2 = self._delivery(self.wh), self._delivery(self.wh2)
        trip = self._trip(self.out_type | self.out_type_2, delivery_1 | delivery_2)
        trip.isl_dock_ids = dock_1 | dock_2
        self.assertEqual(delivery_1.move_ids.location_id, dock_1)
        self.assertEqual(delivery_2.move_ids.location_id, dock_2)
        # a delivery joining the trip later is docked too
        delivery_3 = self._delivery(self.wh2)
        delivery_3.batch_id = trip
        self.assertEqual(delivery_3.move_ids.location_id, dock_2)

    def test_one_dock_per_operation_type(self):
        dock_1, _dock_2 = self._docks()
        other = self.env['stock.location'].create({'name': 'Dock 1b', 'location_id': self.wh.wh_output_stock_loc_id.id})
        trip = self._trip(self.out_type | self.out_type_2, self.env['stock.picking'])
        with self.assertRaises(UserError):
            trip.isl_dock_ids = dock_1 | other

    def test_existing_dock_is_kept(self):
        self._docks()
        trip = self.env['stock.picking.batch'].create({
            'picking_type_id': self.out_type.id, 'dock_id': self.wh.wh_output_stock_loc_id.id})
        self.assertEqual(trip.isl_dock_ids, self.wh.wh_output_stock_loc_id)

    def test_trip_of_two_warehouses_with_their_docks_runs(self):
        self._docks()
        sale_wh2, sale_wh1 = self._delivery(self.wh2), self._delivery(self.wh)
        trip = self._trip(self.out_type | self.out_type_2, sale_wh2 | sale_wh1)
        trip.isl_dock_ids = self.wh.wh_output_stock_loc_id | self.wh2.wh_output_stock_loc_id
        trip.action_isl_submit_trip()
        trip.action_isl_approve_trip()
        trip.action_isl_start_trip()
        self.assertEqual(sale_wh1.location_id, self.transit_loc)
        self.assertEqual(sale_wh2.location_id, self.transit_loc_2)
        for delivery in sale_wh1 | sale_wh2:
            self.record(delivery, 'delivered')
        trip.action_isl_end_trip()
        self.assertEqual(trip.isl_trip_status, 'completed')
        self.assertEqual((sale_wh1 | sale_wh2).mapped('state'), ['done', 'done'])
