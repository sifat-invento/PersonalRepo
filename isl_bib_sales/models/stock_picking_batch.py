from markupsafe import Markup

from odoo import Command, api, fields, models
from odoo.exceptions import UserError, ValidationError

TRIP_STATUSES = [
    ('draft', "Draft"),
    ('to_approve', "Waiting Approval"),
    ('scheduled', "Scheduled"),
    ('in_transit', "In Transit"),
    ('completed', "Completed"),
    ('cancel', "Cancelled"),
]
APPROVAL_SUMMARY = "Trip approval"


class StockPickingBatch(models.Model):
    _inherit = 'stock.picking.batch'

    # Sales BRD 5.8.2 Trip Information (the trip is a standard batch transfer of deliveries)
    isl_departure_time = fields.Datetime(string="Departure Time", copy=False, tracking=True)
    isl_driver_phone = fields.Char(
        string="Driver Contact", compute='_compute_isl_driver_phone', store=True, readonly=False,
        help="Taken from the driver; can be changed for this trip.")
    isl_vehicle_info = fields.Char(string="Vehicle Information", help="Contractual / transportation information.")
    isl_undelivered_picking_ids = fields.Many2many(
        'stock.picking', 'isl_batch_undelivered_picking_rel', 'batch_id', 'picking_id',
        string="Back to Dispatch", copy=False, readonly=True,
        help="Deliveries of this trip that went back to Output (not delivered / remaining quantities) for a next trip.")
    isl_loaded_picking_ids = fields.Many2many(
        'stock.picking', 'isl_batch_loaded_picking_rel', 'batch_id', 'picking_id',
        string="Loaded Transfers", copy=False, readonly=True,
        help="Load to Vehicle transfers (Dispatch -> In Transit) validated by Start Trip.")
    # Transfers tab: the trip's deliveries plus its Not Delivered stops (kept as trip history).
    isl_trip_picking_ids = fields.Many2many(
        'stock.picking', string="Trip Deliveries", compute='_compute_isl_trip_picking_ids',
        inverse='_inverse_isl_trip_picking_ids',
        domain="[('id', 'in', allowed_picking_ids), ('isl_delivery_status', '!=', 'delivered'), "
               "'|', ('batch_id', '=', False), ('batch_id.isl_trip_status', 'in', ('draft', 'completed', 'cancel'))]")
    # Several operation types per trip (deliveries of several warehouses); picking_type_id stays the
    # main one (first selected): it drives the trip form, the warehouse, the sequence and the dock.
    isl_picking_type_ids = fields.Many2many(
        'stock.picking.type', 'isl_batch_picking_type_rel', 'batch_id', 'picking_type_id',
        string="Operation Types", compute='_compute_isl_picking_type_ids', store=True, readonly=False)
    # One dock per operation type: each transfer is docked at the dock of its own operation type
    isl_allowed_dock_ids = fields.Many2many('stock.location', compute='_compute_isl_allowed_dock_ids')
    isl_dock_ids = fields.Many2many(
        'stock.location', 'isl_batch_dock_rel', 'batch_id', 'location_id', string="Docks",
        compute='_compute_isl_dock_ids', store=True, readonly=False)
    # Sales BRD section 4: Draft -> Submit to Logistics -> Scheduled (approved) -> In Transit -> Completed
    isl_trip_status = fields.Selection(
        TRIP_STATUSES, string="Trip Status", compute='_compute_isl_trip_status', store=True, readonly=False,
        copy=False, tracking=True, index=True)

    # Header buttons: Generate Mushok until one is stamped on a stop of the trip, then Regenerate
    isl_mushok63_generated = fields.Boolean(compute='_compute_isl_mushok_generated')
    isl_mushok65_generated = fields.Boolean(compute='_compute_isl_mushok_generated')
    isl_has_consignment = fields.Boolean(compute='_compute_isl_mushok_generated')

    # Smart buttons: every transfer of the trip's deliveries chain (any route / number of steps)
    isl_chain_pick_ids = fields.Many2many('stock.picking', compute='_compute_isl_chain', string="Picks")
    isl_chain_load_ids = fields.Many2many('stock.picking', compute='_compute_isl_chain', string="Loads")
    isl_chain_return_ids = fields.Many2many('stock.picking', compute='_compute_isl_chain', string="Returns")
    isl_chain_load_label = fields.Char(compute='_compute_isl_chain')
    isl_delivery_count = fields.Integer(compute='_compute_isl_chain')
    isl_pick_count = fields.Integer(compute='_compute_isl_chain')
    isl_load_count = fields.Integer(compute='_compute_isl_chain')
    isl_return_count = fields.Integer(compute='_compute_isl_chain')

    @api.depends('picking_type_id')
    def _compute_isl_picking_type_ids(self):
        for batch in self:
            if batch.picking_type_id and batch.picking_type_id not in batch.isl_picking_type_ids:
                batch.isl_picking_type_ids |= batch.picking_type_id

    @api.onchange('isl_picking_type_ids')
    def _onchange_isl_picking_type_ids(self):
        if self.isl_picking_type_ids and self.picking_type_id not in self.isl_picking_type_ids:
            self.picking_type_id = self.isl_picking_type_ids[:1]._origin

    def _isl_sync_main_picking_type(self):
        for batch in self:
            if batch.isl_picking_type_ids and batch.picking_type_id not in batch.isl_picking_type_ids:
                batch.picking_type_id = batch.isl_picking_type_ids[:1]

    @api.model_create_multi
    def create(self, vals_list):
        later_pickings = []
        wizard_types = self.env.context.get('isl_new_batch_types')
        for vals in vals_list:
            if wizard_types and not vals.get('isl_picking_type_ids'):
                main = vals.get('picking_type_id')
                vals['isl_picking_type_ids'] = [Command.set(([main] if main else []) + [
                    type_id for type_id in wizard_types if type_id != main])]
            types = self.new({'isl_picking_type_ids': vals.get('isl_picking_type_ids', [])}).isl_picking_type_ids
            # main type before the batch is named and its transfers are checked
            if not vals.get('picking_type_id') and types:
                vals['picking_type_id'] = types[:1]._origin.id
            # transfers of several types are checked against the saved selection: attach them after it
            later_pickings.append(vals.pop('picking_ids', None) if len(types) > 1 else None)
        batches = super().create(vals_list)
        for batch, pickings in zip(batches, later_pickings):
            if pickings:
                batch.picking_ids = pickings
        return batches

    def write(self, vals):
        res = super().write(vals)
        if 'isl_picking_type_ids' in vals:
            self._isl_sync_main_picking_type()
        if 'isl_dock_ids' in vals:
            self._set_moves_destination_to_dock()
        return res

    @api.depends('isl_picking_type_ids')
    def _compute_allowed_picking_ids(self):
        super()._compute_allowed_picking_ids()
        for batch in self.filtered(lambda b: len(b.isl_picking_type_ids) > 1):
            states = ['waiting', 'confirmed', 'assigned'] + (['draft'] if batch.state == 'draft' else [])
            batch.allowed_picking_ids = self.env['stock.picking'].search([
                ('company_id', '=', batch.company_id.id), ('state', 'in', states),
                ('picking_type_id', 'in', batch.isl_picking_type_ids._origin.ids)])

    @api.depends('isl_picking_type_ids.dock_ids')
    def _compute_isl_allowed_dock_ids(self):
        for batch in self:
            batch.isl_allowed_dock_ids = batch.isl_picking_type_ids.dock_ids

    @api.depends('dock_id')
    def _compute_isl_dock_ids(self):
        # the standard dock (set by hand before, or found from the transfers) is one of the docks
        for batch in self:
            if batch.dock_id and batch.dock_id not in batch.isl_dock_ids:
                batch.isl_dock_ids |= batch.dock_id

    def _isl_dock_of(self, picking_type):
        """The selected dock of an operation type (inside one of its docks)."""
        self.ensure_one()
        return self.isl_dock_ids.filtered(
            lambda dock: any(dock._child_of(type_dock) for type_dock in picking_type.dock_ids))

    @api.constrains('isl_dock_ids', 'isl_picking_type_ids')
    def _check_isl_docks(self):
        for batch in self:
            for picking_type in batch.isl_picking_type_ids:
                if len(batch._isl_dock_of(picking_type)) > 1:
                    raise ValidationError(self.env._(
                        "Select one dock per operation type on %(batch)s (%(type)s has several).",
                        batch=batch.name, type=picking_type.display_name))
            stray = batch.isl_dock_ids.filtered(lambda dock: not any(
                dock._child_of(type_dock) for type_dock in batch.isl_allowed_dock_ids))
            if stray:
                raise ValidationError(self.env._(
                    "%(docks)s is not a dock of the operation types of %(batch)s.",
                    docks=", ".join(stray.mapped('display_name')), batch=batch.name))

    @api.constrains('isl_picking_type_ids')
    def _check_isl_picking_types_one_kind(self):
        for batch in self:
            if len(set(batch.isl_picking_type_ids.mapped('code'))) > 1:
                raise ValidationError(self.env._(
                    "The operation types of %s must all be of the same type (e.g. all Delivery).", batch.name))

    @api.depends('picking_ids', 'isl_undelivered_picking_ids', 'isl_loaded_picking_ids')
    def _compute_isl_chain(self):
        Picking = self.env['stock.picking']
        for batch in self:
            deliveries = batch.picking_ids | batch.isl_undelivered_picking_ids
            # Picks: the Pick transfers (Stock -> Output) of the trip's sales orders
            pick_types = deliveries.picking_type_id.warehouse_id.pick_type_id
            picks = deliveries.sale_id.picking_ids.filtered(lambda p: p.picking_type_id in pick_types)
            # Transit: the transfers Start Trip made (Output -> In Transit)
            loads = batch.isl_loaded_picking_ids
            # Returns: goods sent back In Transit -> Output after a partial / failed delivery
            returns = Picking.search([('move_ids.origin_returned_move_id', 'in', loads.move_ids.ids)]) if loads else Picking
            batch.isl_chain_load_ids = loads
            batch.isl_chain_pick_ids = picks
            batch.isl_chain_return_ids = returns
            batch.isl_chain_load_label = self.env._("Transit")
            # Sales orders delivered on the trip (a partial delivery's remainder belongs to the same order)
            batch.isl_delivery_count = len(deliveries.sale_id) or len(deliveries)
            batch.isl_pick_count = len(picks)
            batch.isl_load_count = len(loads)
            batch.isl_return_count = len(returns)

    def _isl_open_transfers(self, pickings, name):
        self.ensure_one()
        action = {
            'type': 'ir.actions.act_window',
            'name': name,
            'res_model': 'stock.picking',
            'domain': [('id', 'in', pickings.ids)],
            'context': {'create': False},
        }
        if len(pickings) == 1:
            action.update(view_mode='form', res_id=pickings.id)
        else:
            action.update(view_mode='list,form')
        return action

    def action_isl_view_stops(self):
        """Every transfer of the trip's stops (Pick, Transit, Delivery, Return), grouped by sales order."""
        self.ensure_one()
        transfers = (self.picking_ids | self.isl_undelivered_picking_ids | self.isl_chain_pick_ids
                     | self.isl_chain_load_ids | self.isl_chain_return_ids)
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Transfers of %s", self.name),
            'res_model': 'stock.picking',
            'view_mode': 'list,form',
            'views': [(self.env.ref('isl_bib_sales.view_picking_list_isl_trip_orders').id, 'list'), (False, 'form')],
            'domain': [('id', 'in', transfers.ids)],
            'context': {'create': False, 'group_by': ['sale_id'], 'expand': True},
        }

    def action_isl_view_deliveries(self):
        return self._isl_open_transfers(self.picking_ids | self.isl_undelivered_picking_ids, self.env._("Deliveries"))

    def action_isl_view_picks(self):
        return self._isl_open_transfers(self.isl_chain_pick_ids, self.env._("Picks"))

    def action_isl_view_loads(self):
        return self._isl_open_transfers(self.isl_chain_load_ids, self.isl_chain_load_label)

    def action_isl_view_returns(self):
        return self._isl_open_transfers(self.isl_chain_return_ids, self.env._("Returns"))

    isl_vehicle_warning = fields.Char(compute='_compute_isl_vehicle_warning')

    @api.depends('vehicle_id', 'driver_id', 'isl_trip_status')
    def _compute_isl_vehicle_warning(self):
        active = ('to_approve', 'scheduled', 'in_transit')
        for batch in self:
            batch.isl_vehicle_warning = False
            if batch.isl_trip_status in ('completed', 'cancel') or not (batch.vehicle_id or batch.driver_id):
                continue
            others = self.search([('id', '!=', batch._origin.id or 0), ('isl_trip_status', 'in', active), '|',
                                  ('vehicle_id', '=', batch.vehicle_id.id or -1), ('driver_id', '=', batch.driver_id.id or -1)])
            parts = []
            for other in others:
                what = [label for label, same in ((self.env._("vehicle"), other.vehicle_id == batch.vehicle_id and batch.vehicle_id),
                                                  (self.env._("driver"), other.driver_id == batch.driver_id and batch.driver_id)) if same]
                parts.append(self.env._("%(trip)s (%(status)s) uses the same %(what)s", trip=other.name,
                                        status=dict(other._fields['isl_trip_status']._description_selection(self.env))[other.isl_trip_status],
                                        what=" and ".join(what)))
            if parts:
                batch.isl_vehicle_warning = "; ".join(parts) + "."

    @api.depends('driver_id')
    def _compute_isl_driver_phone(self):
        for batch in self:
            batch.isl_driver_phone = batch.driver_id.phone

    def _isl_is_trip(self):
        self.ensure_one()
        return not self.is_wave and (
            self.picking_type_code == 'outgoing'
            or (self.picking_ids and all(p.picking_type_code == 'outgoing' for p in self.picking_ids)))

    @api.depends('picking_ids')
    def _compute_isl_trip_picking_ids(self):
        for batch in self:
            batch.isl_trip_picking_ids = batch.picking_ids

    def _inverse_isl_trip_picking_ids(self):
        for batch in self:
            if set(batch.isl_trip_picking_ids.ids) != set(batch.picking_ids.ids):
                batch.picking_ids = [Command.set(batch.isl_trip_picking_ids.ids)]

    @api.depends('state')
    def _compute_isl_trip_status(self):
        # Set by the trip buttons; follows the batch when it is done (e.g. its last delivery
        # validated) or cancelled.
        for batch in self:
            # A trip is completed only by End Trip (its checks), never by the batch becoming done
            if batch.state == 'cancel':
                batch.isl_trip_status = 'cancel'
            elif not batch.isl_trip_status:
                batch.isl_trip_status = 'draft'

    # ------------------------------------------------------------------
    # Trip flow
    # ------------------------------------------------------------------
    def action_isl_submit_trip(self):
        """Warehouse submits the trip to Logistics for approval (SAL-BR-034: vehicle, driver, deliveries)."""
        for batch in self:
            if batch.isl_trip_status != 'draft' or batch.state != 'draft':
                raise UserError(self.env._("Only draft trips can be submitted."))
            missing = []
            if not batch.picking_type_id:
                missing.append(self.env._("Operation Type (Warehouse)"))
            if not batch.scheduled_date:
                missing.append(self.env._("Trip Date"))
            if not batch.vehicle_id:
                missing.append(self.env._("Vehicle"))
            if not batch.driver_id:
                missing.append(self.env._("Driver"))
            if not batch.picking_ids:
                missing.append(self.env._("Deliveries"))
            if missing:
                raise UserError(self.env._("Complete %(trip)s before submitting it: %(fields)s.",
                                           trip=batch.name, fields=", ".join(missing)))
            batch._isl_check_deliveries_ready()
            batch._isl_check_deliveries_invoiced()
            batch.isl_trip_status = 'to_approve'
            group = self.env.ref('isl_bib_sales.group_isl_logistics_approver', raise_if_not_found=False)
            for user in (group.user_ids if group else self.env['res.users']):
                batch.activity_schedule('mail.mail_activity_data_todo', user_id=user.id,
                                        summary=self.env._(APPROVAL_SUMMARY))
        return True

    def _isl_check_logistics_approver(self):
        if not self.env.user.has_group('isl_bib_sales.group_isl_logistics_approver'):
            raise UserError(self.env._("Only a Logistics Approver can approve or reject trips."))

    def action_isl_approve_trip(self):
        """Logistics approval: the trip becomes Scheduled and its documents can be printed."""
        self._isl_check_logistics_approver()
        for batch in self:
            if batch.isl_trip_status != 'to_approve':
                raise UserError(self.env._("%s is not waiting for approval.", batch.name))
            batch._isl_check_deliveries_invoiced()
            batch.with_context(isl_trip_approval=True).action_confirm()
            batch.isl_trip_status = 'scheduled'
            batch._isl_close_approval_activities()
            batch._isl_prepare_invoices()
        return True

    def _isl_prepare_invoices(self):
        """Sales BRD section 4: once the trip is approved, the customer invoice travels with the goods.
        Each sales order still to invoice gets its invoice in Ready (numbered, still editable): after the
        trip, Accounts adjusts it to the delivered quantity and confirms it."""
        self.ensure_one()
        orders = self.picking_ids.sale_id.filtered(
            lambda o: o.isl_order_type == 'sale' and any(
                not line.display_type and line.qty_to_invoice > 0 for line in o.order_line))
        invoices = self.env['account.move']
        for order in orders:
            # one invoice per sales order (created by the system: the approver need not be an accountant)
            invoice = order.sudo()._create_invoices()
            invoice.action_isl_ready()
            invoices |= invoice
        if invoices:
            self.message_post(body=self.env._(
                "Invoices ready for the trip: %s", ", ".join(invoices.mapped('name'))))
        return invoices

    def action_isl_reject_trip(self):
        self._isl_check_logistics_approver()
        for batch in self:
            if batch.isl_trip_status != 'to_approve':
                raise UserError(self.env._("%s is not waiting for approval.", batch.name))
            batch.isl_trip_status = 'draft'
            batch._isl_close_approval_activities()
            batch.message_post(body=self.env._("Trip sent back to Draft by Logistics."))
        return True

    def _isl_close_approval_activities(self):
        summary = self.env._(APPROVAL_SUMMARY)
        self.activity_ids.filtered(lambda a: a.summary == summary).unlink()

    def _set_moves_destination_to_dock(self):
        # stock_fleet docks the deliveries at the trip dock (Output) whenever a delivery joins / rejoins the
        # batch; once the trip has left, its deliveries leave from In Transit and must stay there.
        started = self.filtered(lambda b: b._isl_is_trip() and b.isl_trip_status in ('in_transit', 'completed'))
        docked = (self - started).filtered('isl_dock_ids')
        res = super(StockPickingBatch, self - started - docked)._set_moves_destination_to_dock()
        # each transfer at the dock of its own operation type (warehouse); none selected: standard reset
        for batch in docked:
            for picking in batch.picking_ids:
                dock = batch._isl_dock_of(picking.picking_type_id)[:1]
                if not dock:
                    picking._reset_location()
                elif picking.picking_type_id.code in ('internal', 'incoming'):
                    picking.move_ids.write({'location_dest_id': dock.id})
                else:
                    picking.move_ids.write({'location_id': dock.id})
        return res

    def _sanity_check(self):
        # A trip keeps its delivered (done) stops: only open transfers must be allowed ones.
        trips = self.filtered(lambda b: b._isl_is_trip())
        super(StockPickingBatch, self - trips)._sanity_check()
        for batch in trips:
            wrong = batch.picking_ids.filtered(lambda p: p.state not in ('done', 'cancel')) - batch.allowed_picking_ids
            if wrong:
                raise UserError(self.env._(
                    "The following transfers cannot be added to trip %(trip)s. Please check their states and "
                    "operation types.\n\nIncompatibilities: %(pickings)s",
                    trip=batch.name, pickings=wrong.mapped('name')))

    def action_confirm(self):
        if not self.env.context.get('isl_trip_approval') and self._isl_is_trip():
            if self.picking_type_id.auto_batch:
                raise UserError(self.env._(
                    "%(batch)s was created automatically because Automatic Batches is turned on for the "
                    "operation type %(type)s, but a trip cannot be confirmed automatically.\n"
                    "Turn off Automatic Batches on that operation type (Inventory > Configuration > "
                    "Operation Types) and create the trip by hand.",
                    batch=self.name, type=self.picking_type_id.display_name))
            raise UserError(self.env._(
                "%s is a trip: it cannot be confirmed directly. Use Submit to Logistics; "
                "the trip is confirmed when Logistics approves it.", self.name))
        return super().action_confirm()

    def _isl_check_deliveries_ready(self):
        """SAL-BR-033: only delivery-ready deliveries travel (picked, goods reserved or waiting in Dispatch)."""
        self.ensure_one()
        not_ready = self.picking_ids.filtered(
            lambda p: p.state not in ('done', 'cancel') and not p._isl_is_delivery_ready())
        if not_ready:
            raise UserError(self.env._(
                "These deliveries are not ready for the trip (picking not completed): %s",
                ", ".join(not_ready.mapped('name'))))

    def _isl_check_deliveries_invoiced(self):
        """A Sales Order delivery travels with its invoice: the trip leaves Draft only when every one has it
        (the invoice may have been cancelled after the delivery joined the trip). Consignment has none."""
        self.ensure_one()
        missing = self.picking_ids.filtered(
            lambda p: p.state != 'cancel' and p.sale_id.isl_order_type == 'sale' and not p.sale_id.invoice_ids.filtered(
                lambda m: m.move_type == 'out_invoice' and m.state != 'cancel'))
        if missing:
            raise UserError(self.env._(
                "These deliveries have no invoice: %s. Create their invoices before the trip goes forward.",
                ", ".join(missing.mapped('name'))))

    def action_isl_start_trip(self):
        """Departure: the goods of every delivery are loaded (Load to Vehicle: Dispatch -> In Transit)."""
        for batch in self:
            if batch.isl_trip_status != 'scheduled':
                raise UserError(self.env._("%s must be Scheduled (approved) before departure.", batch.name))
            if not batch.vehicle_id or not batch.driver_id:
                raise UserError(self.env._("Set the Vehicle and Driver of %s before departure.", batch.name))
            batch._isl_check_deliveries_ready()
            batch._isl_load_to_transit()
            batch.write({'isl_departure_time': fields.Datetime.now(), 'isl_trip_status': 'in_transit'})
        return True

    def _isl_load_to_transit(self):
        """Load to Vehicle: the goods of every open delivery move to In Transit (its route Load, or a
        Load created for deliveries that do not have one)."""
        self.ensure_one()
        deliveries = self.picking_ids.filtered(
            lambda p: p.state not in ('done', 'cancel') and p.isl_delivery_status == 'pending')
        loads = deliveries._isl_pending_loads()
        for delivery in deliveries.filtered(lambda p: p.state == 'assigned' and not p._isl_pending_loads()):
            loads |= delivery._isl_create_transit_load()
        if loads:
            loads.action_assign()
            loads._isl_validate_for_trip()
            deliveries.action_assign()
            self.isl_loaded_picking_ids = [Command.link(load.id) for load in loads]
        deliveries.write({'isl_last_trip_id': self.id})

    @api.depends('picking_ids.isl_mushok_state', 'picking_ids.isl_mushok65_state', 'picking_ids.sale_id.isl_order_type')
    def _compute_isl_mushok_generated(self):
        for batch in self:
            batch.isl_mushok63_generated = any(
                p.isl_mushok_state and p.isl_mushok_state != 'not_generated' for p in batch.picking_ids)
            batch.isl_has_consignment = any(p.sale_id.isl_order_type == 'consignment' for p in batch.picking_ids)
            batch.isl_mushok65_generated = any(
                p.isl_mushok65_state and p.isl_mushok65_state != 'not_generated' for p in batch.picking_ids)

    def _isl_generate_mushok(self, kind):
        """Stamp the Mushok of every stop of the trip, without printing: 6.3 on the customer invoice
        (Sales Order) or on the order itself (Consignment), 6.5 on the Consignment order only."""
        self.ensure_one()
        if self.isl_trip_status == 'draft':
            raise UserError(self.env._("Submit %s before generating Mushok.", self.name))
        stops = self.picking_ids.filtered(lambda p: p.state != 'cancel' and p.sale_id)
        orders = stops.sale_id
        consignments = orders.filtered(lambda o: o.isl_order_type == 'consignment')
        if kind == '6.5':
            targets = [(consignments, 'action_isl_generate_mushok_65')]
        else:
            invoices = stops.isl_invoice_id.filtered(lambda m: m.move_type == 'out_invoice')
            targets = [(invoices, 'action_isl_generate_mushok'), (consignments, 'action_isl_generate_mushok')]
        if not any(records for records, _method in targets):
            raise UserError(self.env._("No delivery of %(trip)s needs Mushok %(kind)s.", trip=self.name, kind=kind))
        done = self.env['stock.picking']
        for records, method in targets:
            for record in records:
                getattr(record, method)()   # the action returns the print; the trip only generates
            field = 'sale_id' if records._name == 'sale.order' else 'isl_invoice_id'
            done |= stops.filtered(lambda p: p[field] in records)
        self.message_post(body=self.env._("Mushok %(kind)s generated for: %(stops)s",
                                          kind=kind, stops=", ".join(done.mapped('name'))))
        return True

    def action_isl_generate_mushok_63(self):
        for batch in self:
            batch._isl_generate_mushok('6.3')
        return True

    def action_isl_generate_mushok_65(self):
        for batch in self:
            batch._isl_generate_mushok('6.5')
        return True

    def action_isl_print_trip_documents(self):
        """One PDF with every stop's invoice, Mushok 6.3 and customer PO: the papers travelling with the vehicle."""
        self.ensure_one()
        if self.isl_trip_status not in ('scheduled', 'in_transit', 'completed'):
            raise UserError(self.env._("Trip documents are printed once the trip is approved (Scheduled)."))
        stops = self.picking_ids.filtered(lambda p: p._isl_trip_documents())
        if not stops:
            raise UserError(self.env._("No documents to print yet (invoice, Mushok or customer PO)."))
        stops.write({'isl_documents_printed': fields.Datetime.now()})
        self.message_post(body=self.env._("Trip documents printed for: %s", ", ".join(stops.mapped('name'))))
        return {'type': 'ir.actions.act_url', 'url': '/isl_bib_sales/trip_documents/batch/%s' % self.id, 'target': 'new'}

    def action_isl_end_trip(self):
        """End Trip: closes the trip only when everything it carried is accounted for."""
        for batch in self:
            if batch.isl_trip_status != 'in_transit':
                raise UserError(self.env._("%s is not In Transit.", batch.name))
            # writes on a trip left without stops would make the standard batch cancel itself
            batch = batch.with_context(isl_trip_ending=True)
            batch._isl_check_trip_end(applied=False)
            # Recorded results are applied to stock now (corrections were possible until here)
            batch.picking_ids._isl_apply_trip_result()
            batch._isl_check_trip_end()
            stops = batch.picking_ids
            back = stops.filtered(lambda p: p.isl_delivery_status == 'not_delivered')
            summary = {
                'delivered': stops.filtered(lambda p: p.isl_delivery_status == 'delivered'),
                'partial': stops.filtered(lambda p: p.isl_delivery_status == 'partial'),
                'not_delivered': back,
            }
            # Not Delivered stops go back to Dispatch: they leave this trip (listed in its
            # "Back to Dispatch" tab) and wait in Output for the next trip.
            if back:
                # the Trip Date is computed from the trip's transfers: keep it when stops leave the trip
                trip_date = batch.scheduled_date
                batch.isl_undelivered_picking_ids = [Command.link(p.id) for p in back]
                back.with_context(isl_trip_action=True).write({'batch_id': False})
                batch.scheduled_date = trip_date
            if batch.state != 'done':
                batch.state = 'done'
            batch.isl_trip_status = 'completed'
            lines = []
            for label, pickings in ((self.env._("Delivered"), summary['delivered']),
                                    (self.env._("Partially delivered"), summary['partial']),
                                    (self.env._("Not delivered"), summary['not_delivered'])):
                if pickings:
                    lines.append("%s: %s" % (label, ", ".join(
                        "%s (%s)" % (p.name, p.isl_not_delivered_reason) if p.isl_not_delivered_reason else p.name
                        for p in pickings)))
            waiting = batch.isl_undelivered_picking_ids.filtered(lambda p: p.state not in ('done', 'cancel'))
            if waiting:
                lines.append(self.env._("Back to Dispatch for the next trip: %s", ", ".join(waiting.mapped('name'))))
            batch.message_post(body=Markup("<br/>").join([self.env._("Trip ended.")] + lines))
        return True

    def _isl_check_trip_end(self, applied=True):
        """Every stop has an outcome, every Transit / return transfer is done, and per product the goods
        loaded on the vehicle = delivered + returned (nothing of this trip is left In Transit)."""
        self.ensure_one()

        def qty(product, value):
            text = ('%.2f' % value).rstrip('0').rstrip('.')
            return '%s %s' % (text, product.uom_id.name)

        sections = []
        pending = self.picking_ids.filtered(lambda p: p.isl_delivery_status == 'pending')
        if pending:
            sections.append((self.env._("Deliveries without a recorded result (Record Delivery):"),
                             ["%s – %s" % (p.name, p.partner_id.display_name) for p in pending]))
        loads = self.isl_loaded_picking_ids
        returns = self.env['stock.picking'].search([('move_ids.origin_returned_move_id', 'in', loads.move_ids.ids)]) if loads else self.env['stock.picking']
        open_transfers = (loads | returns).filtered(lambda p: p.state not in ('done', 'cancel'))
        if open_transfers:
            sections.append((self.env._("Transit transfers not completed:"),
                             ["%s – %s" % (p.name, p.picking_type_id.name) for p in open_transfers]))
        # Goods left on the vehicle: only reported once every stop has its outcome (until then they
        # are simply still to be delivered)
        if applied and not pending:
            transit = loads.location_dest_id
            balance = {}
            for move in loads.move_ids.filtered(lambda m: m.state == 'done'):
                balance[move.product_id] = balance.get(move.product_id, 0.0) + move.product_qty
            for move in returns.move_ids.filtered(lambda m: m.state == 'done'):
                balance[move.product_id] = balance.get(move.product_id, 0.0) - move.product_qty
            delivered = loads.move_ids.move_dest_ids.filtered(
                lambda m: m.state == 'done' and m.location_id in transit and m.picking_type_id.code == 'outgoing')
            for move in delivered:
                balance[move.product_id] = balance.get(move.product_id, 0.0) - move.product_qty
            left = [(product, value) for product, value in balance.items()
                    if product.uom_id.compare(value, 0.0) != 0]
            if left:
                sections.append((self.env._("Goods still on the vehicle (loaded, but neither delivered nor returned):"),
                                 ["%s – %s" % (product.display_name, qty(product, value)) for product, value in left]))
        if sections:
            body = "\n\n".join(title + "\n" + "\n".join("   • " + line for line in lines) for title, lines in sections)
            raise UserError(self.env._(
                "Trip %(trip)s can't be ended yet.\n\n%(body)s\n\n"
                "Record the delivery result of each stop on the Transfers tab, then click End Trip again.",
                trip=self.name, body=body))

    def action_done(self):
        # Validating the whole trip: only delivered stops are validated; Not Delivered stops stay
        # listed on this trip and remain open for the next trip.
        for batch in self:
            undelivered = batch.picking_ids.filtered(lambda p: p.isl_delivery_status == 'not_delivered')
            if undelivered:
                batch.isl_undelivered_picking_ids = [(4, p.id) for p in undelivered]
                undelivered.with_context(isl_trip_action=True).write({'batch_id': False})
        return super().action_done()

    def action_cancel(self):
        if self.env.context.get('isl_trip_ending'):
            # standard batches cancel themselves when their last transfer leaves; a trip that is
            # being ended (all stops not delivered) is completed instead
            return True
        # Once the trip has left, every stop ends as Delivered or Not Delivered (goods are In Transit)
        started = self.filtered(lambda b: b.isl_trip_status in ('in_transit', 'completed'))
        if started:
            raise UserError(self.env._(
                "%s has already started: mark each delivery Delivered or Not Delivered instead of cancelling.",
                ", ".join(started.mapped('name'))))
        res = super(StockPickingBatch, self.with_context(isl_trip_action=True)).action_cancel()
        self.isl_trip_status = 'cancel'
        self._isl_close_approval_activities()
        return res
