from odoo import Command, api, fields, models
from odoo.exceptions import UserError

from .isl_mushok_mixin import MUSHOK_STATES


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    # Sales BRD 5.8.2: per-delivery information on the trip
    isl_customer_department_id = fields.Many2one(
        related='sale_id.isl_customer_department_id', string="Customer Department")
    isl_delivery_address = fields.Char(related='partner_id.contact_address', string="Delivery Address")
    isl_contact_person_id = fields.Many2one(
        'res.partner', string="Contact Person", compute='_compute_isl_contact_person_id')
    isl_contact_phone = fields.Char(compute='_compute_isl_contact_person_id', string="Contact Number")
    isl_trip_status = fields.Selection(related='batch_id.isl_trip_status', string="Trip Status")
    isl_last_trip_id = fields.Many2one(
        'stock.picking.batch', string="Trip", copy=False, readonly=True, index='btree_not_null',
        help="Trip that carried / processed this transfer (delivery, Transit load, return, remainder).")
    isl_not_delivered_reason = fields.Char(string="Delivery Reason", copy=False, tracking=True,
                                           help="Why the delivery was not delivered or only partially delivered.")
    isl_documents_printed = fields.Datetime(
        string="Documents Printed", copy=False, readonly=True,
        help="Last print of the delivery documents (Invoice, Mushok, Customer PO) for the trip.")
    isl_invoice_id = fields.Many2one('account.move', string="Customer Invoice", compute='_compute_isl_invoice_id', store=True)
    isl_invoice_amount = fields.Monetary(related='isl_invoice_id.amount_total', string="Grand Total",
                                         currency_field='isl_invoice_currency_id')
    isl_invoice_currency_id = fields.Many2one(related='isl_invoice_id.currency_id')
    isl_invoice_ref = fields.Char(string="Invoice", compute='_compute_isl_invoice_ref')
    isl_mushok_state = fields.Selection(
        MUSHOK_STATES, string="Mushok", compute='_compute_isl_mushok_state',
        help="Mushok 6.3 of the customer invoice or of the consignment order.")
    isl_mushok65_state = fields.Selection(related='sale_id.isl_mushok65_state', string="Mushok 6.5")
    isl_delivery_status = fields.Selection(
        [('pending', "Pending"), ('delivered', "Delivered"), ('partial', "Partially Delivered"),
         ('not_delivered', "Not Delivered")],
        string="Delivery Completion Status", default='pending', copy=False, tracking=True)

    # Trip line documents: the delivery's own attachments (same files as in its chatter)
    isl_attachment_ids = fields.Many2many(
        'ir.attachment', string="Documents", compute='_compute_isl_attachment_ids',
        inverse='_inverse_isl_attachment_ids')

    def _compute_isl_attachment_ids(self):
        attachments = self.env['ir.attachment'].search(
            [('res_model', '=', self._name), ('res_id', 'in', self.ids)], order='id')
        for picking in self:
            picking.isl_attachment_ids = attachments.filtered(lambda a: a.res_id == picking.id)

    def _inverse_isl_attachment_ids(self):
        Attachment = self.env['ir.attachment']
        for picking in self:
            current = Attachment.search([('res_model', '=', self._name), ('res_id', '=', picking.id)])
            (current - picking.isl_attachment_ids).unlink()
            (picking.isl_attachment_ids - current).write({'res_model': self._name, 'res_id': picking.id})
            # Posted in the chatter like files attached there (uploads are already linked to the
            # delivery, so "new" means not shown in a chatter message yet)
            posted = self.env['mail.message'].search([
                ('model', '=', self._name), ('res_id', '=', picking.id),
                ('attachment_ids', 'in', picking.isl_attachment_ids.ids),
            ]).attachment_ids
            new = picking.isl_attachment_ids - posted
            if new:
                picking.message_post(body=self.env._("Delivery documents attached."), attachment_ids=new.ids)
                # Same files on the trip's chatter
                if picking.batch_id:
                    picking.batch_id.message_post(
                        body=self.env._("Delivery documents attached on %s.", picking._get_html_link()),
                        attachment_ids=new.ids)

    @api.depends('partner_id.phone', 'partner_id.is_company', 'partner_id.child_ids')
    def _compute_isl_contact_person_id(self):
        # Delivery stop contact: the delivery contact itself, or the first contact person of a company address
        for picking in self:
            partner = picking.partner_id
            person = partner
            if partner.is_company:
                person = partner.child_ids.filtered(lambda c: c.type == 'contact')[:1] or partner
            picking.isl_contact_person_id = person
            picking.isl_contact_phone = person.phone or partner.phone

    @api.depends('isl_invoice_id.name', 'isl_invoice_id.isl_invoice_status')
    def _compute_isl_invoice_ref(self):
        # Number + status ("INV/26-27/0001 · Ready"): Odoo's own invoice name says "Draft" for Ready invoices
        labels = dict(self.env['account.move']._fields['isl_invoice_status']._description_selection(self.env))
        for picking in self:
            invoice = picking.isl_invoice_id
            picking.isl_invoice_ref = invoice and '%s · %s' % (
                invoice.name if invoice.name and invoice.name != '/' else self.env._("Draft"),
                labels.get(invoice.isl_invoice_status, '')) or False

    @api.depends('isl_invoice_id.isl_mushok_state', 'sale_id.isl_order_type', 'sale_id.isl_mushok_state')
    def _compute_isl_mushok_state(self):
        for picking in self:
            order = picking.sale_id
            if order.isl_order_type == 'consignment':
                picking.isl_mushok_state = order.isl_mushok_state
            else:
                picking.isl_mushok_state = picking.isl_invoice_id.isl_mushok_state

    @api.depends('sale_id.invoice_ids.state')
    def _compute_isl_invoice_id(self):
        for picking in self:
            invoices = picking.sale_id.invoice_ids.filtered(lambda m: m.move_type == 'out_invoice' and m.state != 'cancel')
            picking.isl_invoice_id = invoices.sorted('id')[-1:] if invoices else False

    def _action_done(self):
        res = super()._action_done()
        self.filtered(lambda p: p.picking_type_code == 'outgoing' and p.isl_delivery_status == 'pending').isl_delivery_status = 'delivered'
        return res

    def write(self, vals):
        if 'batch_id' in vals and not self.env.context.get('isl_trip_action'):
            self._isl_check_trip_change(vals['batch_id'])
        # Re-dispatch: a Not Delivered stop put on another trip stays listed on the old trip
        # (history) and is pending again on the new one.
        if 'batch_id' in vals and 'isl_delivery_status' not in vals:
            undelivered = self.filtered(lambda p: p.isl_delivery_status == 'not_delivered')
            for picking in undelivered.filtered(lambda p: p.batch_id and p.batch_id.id != vals['batch_id']):
                picking.batch_id.isl_undelivered_picking_ids = [(4, picking.id)]
            redispatched = undelivered.filtered(lambda p: vals['batch_id'] and p.batch_id.id != vals['batch_id'])
            if redispatched:
                super(StockPicking, redispatched).write({'isl_delivery_status': 'pending', 'isl_not_delivered_reason': False})
        res = super().write(vals)
        # stock_fleet docks a joining transfer only through the batch's single dock: dock it at its own
        batch = self.env['stock.picking.batch'].browse(vals.get('batch_id'))
        if batch.isl_dock_ids and not batch.dock_id:
            batch._set_moves_destination_to_dock()
        return res

    # ------------------------------------------------------------------
    # Trip flow (2-step delivery): Pick (Stock -> Output, validated by hand after QC)
    # -> Delivery Order (Output -> Customer, only through a trip). Start Trip moves the goods
    # Output -> In Transit (operation type whose destination is the warehouse transit location);
    # Delivered validates the delivered quantity; what is not delivered goes back to Output.
    # ------------------------------------------------------------------
    def _isl_is_customer_delivery(self):
        """Delivery order from a warehouse that travels on trips: to a customer, or to a consignment
        partner's Consignment Location (Sales BRD 5.8: the trip also carries consignment deliveries)."""
        self.ensure_one()
        warehouse = self.picking_type_id.warehouse_id
        if not (self.picking_type_code == 'outgoing' and warehouse
                and self.location_id._child_of(warehouse.view_location_id)):
            return False
        return self.location_dest_id.usage == 'customer' or self._isl_is_consignment_delivery()

    def _isl_is_consignment_delivery(self):
        """Delivery of a Consignment Order into the partner's Consignment Location."""
        self.ensure_one()
        consignment = self.sale_id.partner_id.commercial_partner_id.isl_consignment_location_id
        return bool(self.sale_id.isl_order_type == 'consignment' and consignment
                    and self.location_dest_id == consignment)

    def _isl_update_consignment_accepted(self):
        """SAL-FR-015 / SAL-BR-029: the Consignment Invoice follows what the partner accepted on the trips
        (goods delivered into the Consignment Location, less returns from it)."""
        for order in self.filtered(lambda p: p._isl_is_consignment_delivery()).sale_id:
            lines = order.order_line.filtered(lambda l: not l.display_type and l.product_id)
            lines.invalidate_recordset(['isl_dispatched_qty'])
            for line in lines:
                line.isl_accepted_qty = line.isl_dispatched_qty

    def _isl_transit_type(self):
        """The warehouse Transit operation type (Output -> In Transit)."""
        self.ensure_one()
        return self.env['stock.picking.type'].search([
            ('warehouse_id', '=', self.picking_type_id.warehouse_id.id), ('code', '=', 'internal'),
            ('default_location_dest_id.usage', '=', 'transit'),
        ], limit=1)

    def _isl_pending_loads(self):
        """Open transfers bringing this delivery's goods to its source location."""
        return self.move_ids.move_orig_ids.filtered(
            lambda m: m.state not in ('done', 'cancel') and m.location_dest_id == m.move_dest_ids[:1].location_id
        ).picking_id

    def _isl_create_transit_load(self):
        """Start Trip: a Transit transfer moves the delivery's goods from its source (Output) to In Transit;
        the delivery then leaves from In Transit."""
        self.ensure_one()
        transit_type = self._isl_transit_type()
        transit = transit_type.default_location_dest_id
        if not transit_type:
            raise UserError(self.env._(
                "Configure a Transit operation type (to the In Transit location) for warehouse %s.",
                self.picking_type_id.warehouse_id.display_name))
        if self.location_id == transit:
            return self.env['stock.picking']
        moves = self.move_ids.filtered(lambda m: m.state not in ('done', 'cancel'))
        self.do_unreserve()
        load_moves = self.env['stock.move'].create([{
            'product_id': move.product_id.id,
            'product_uom_qty': move.product_uom_qty,
            'product_uom': move.product_uom.id,
            'location_id': self.location_id.id,
            'location_dest_id': transit.id,
            'location_final_id': transit.id,
            'picking_type_id': transit_type.id,
            'partner_id': self.partner_id.id,
            'origin': '%s · %s' % (self.batch_id.name, self.name) if self.batch_id else self.name,
            'company_id': self.company_id.id,
            'reference_ids': [Command.set(move.reference_ids.ids)],
            'move_dest_ids': [Command.set(move.ids)],
            # Same sales order line as the delivery (like the Pick): the transfer is listed under its order
            'sale_line_id': move.sale_line_id.id,
        } for move in moves])
        self.write({'location_id': transit.id})
        moves.write({'location_id': transit.id, 'procure_method': 'make_to_order'})
        # The Transit transfer is the only supply of the delivery from now on
        for move, load_move in zip(moves, load_moves):
            move.move_orig_ids = [Command.set(load_move.ids)]
        load_moves._action_confirm()
        load_moves._action_assign()
        (self | load_moves.picking_id).write({'isl_last_trip_id': self.batch_id.id})
        return load_moves.picking_id

    def _isl_trip_not_required(self):
        """Sales Order (not a Consignment Order) of a customer holding a consignment location, delivered
        from a Consignment Warehouse: validated on the transfer, no trip."""
        self.ensure_one()
        return bool(self.picking_type_id.warehouse_id.isl_consignment
                    and self.sale_id.isl_order_type == 'sale'
                    and self.sale_id._isl_consignment_source())

    def _isl_is_trip_load(self):
        """Internal transfer feeding a delivery order (Transit, return to Output): processed by the trip."""
        self.ensure_one()
        return self.picking_type_code == 'internal' and any(
            p.picking_type_code == 'outgoing' for p in self.move_ids.move_dest_ids.picking_id)

    def _isl_is_delivery_ready(self):
        """SAL-BR-033 delivery-ready: the delivery's goods are picked and reserved in Output."""
        self.ensure_one()
        return self.state == 'assigned'

    def button_validate(self):
        if not self.env.context.get('isl_trip_action'):
            locked = self.filtered(
                lambda p: not p._isl_trip_not_required()
                and (p._isl_is_trip_load() or p._isl_is_customer_delivery()))
            if locked:
                raise UserError(self.env._(
                    "%s is delivered through a trip (Start Trip / Delivered), not validated manually.",
                    ", ".join(locked.mapped('name'))))
        # Standard batch transfers drop a transfer validated on its own while the others are still open;
        # a delivered stop stays on its trip.
        trips = {p.id: p.batch_id for p in self
                 if self.env.context.get('isl_trip_action') and p.batch_id and p.batch_id._isl_is_trip()}
        res = super().button_validate()
        for picking in self.filtered(lambda p: p.state == 'done' and p.id in trips and not p.batch_id):
            picking.batch_id = trips[picking.id]
        return res

    def _isl_validate_for_trip(self):
        """Validate in full (Transit transfers, returns to Output)."""
        res = self.with_context(isl_trip_action=True, skip_backorder=True,
                                picking_ids_not_to_backorder=self.ids).button_validate()
        not_done = self.filtered(lambda p: p.state != 'done')
        if not_done:
            names = ", ".join(not_done.mapped('name'))
            if isinstance(res, dict) and res.get('type') == 'ir.actions.act_window':
                # A standard pre-validation wizard (SMS confirmation, expired lots, quality checks,
                # backorder...) stopped the validation: say which one instead of blaming the quantities.
                raise UserError(self.env._(
                    "%(pickings)s could not be validated: a confirmation step is waiting (%(wizard)s). "
                    "Complete or disable it (Inventory > Configuration > Settings) and try again.",
                    pickings=names, wizard=res.get('name') or res.get('res_model')))
            raise UserError(self.env._(
                "%s could not be validated (check its quantities / quality checks).", names))
        return res

    def _isl_return_to_output(self, reason, trip=None):
        """Goods of this open delivery come back In Transit -> Output (standard return of the Transit
        transfer, with the reason); the delivery leaves from Output again and can go on another trip."""
        self.ensure_one()
        moves = self.move_ids.filtered(lambda m: m.state not in ('done', 'cancel'))
        transit_moves = moves.move_orig_ids.filtered(
            lambda m: m.state == 'done' and m.location_dest_id == self.location_id)
        if not transit_moves:
            return self.env['stock.picking']
        self.do_unreserve()
        to_return = {}
        for move in moves:
            origin = move.move_orig_ids & transit_moves
            if origin:
                qty = move.product_uom._compute_quantity(move.product_uom_qty, origin[:1].product_uom)
                to_return[origin[:1]] = to_return.get(origin[:1], 0.0) + qty
        returns = self.env['stock.picking']
        for transfer in transit_moves.picking_id:
            wizard = self.env['stock.return.picking'].with_context(
                active_id=transfer.id, active_ids=transfer.ids, active_model='stock.picking').create(
                {'isl_return_reason': self.env._("%(delivery)s: %(reason)s", delivery=self.name, reason=reason)})
            for line in wizard.product_return_moves:
                line.quantity = min(to_return.get(line.move_id, 0.0), line.move_id.quantity)
            returns |= self.env['stock.picking'].browse(wizard.action_create_returns()['res_id'])
        for return_move in returns.move_ids.filtered(lambda m: not m.sale_line_id):
            return_move.sale_line_id = return_move.origin_returned_move_id.sale_line_id
        trip = trip if trip is not None else self.batch_id
        if trip:
            for returned in returns:
                returned.write({'isl_last_trip_id': trip.id, 'origin': '%s · %s' % (trip.name, returned.origin)})
        output = transit_moves[:1].location_id
        # The return feeds the delivery: it leaves from Output again (and no other rule of Output applies)
        self.write({'location_id': output.id})
        for move in moves:
            move.write({
                'location_id': output.id,
                'move_orig_ids': [Command.set(returns.move_ids.filtered(
                    lambda r: r.origin_returned_move_id in move.move_orig_ids).ids)],
            })
        returns.action_assign()
        returns._isl_validate_for_trip()
        self.action_assign()
        return returns

    def _isl_deliver(self, quantities, reason=False):
        """Delivered: validate the delivered quantities. A partial delivery leaves the rest in a new
        delivery order (same sales order) that goes back to Output for another trip."""
        self.ensure_one()
        batch = self.batch_id
        partial = any(move.product_uom.compare(qty, move.product_uom_qty) < 0 for move, qty in quantities.items())
        if not partial:
            self.action_assign()
            self._isl_validate_for_trip()
            return True
        for move, qty in quantities.items():
            move.quantity = qty
            move.picked = True
        # Delivery types do not create backorders (BIB setting "Never"): on a trip the undelivered rest is
        # kept as a new delivery order (backorder) of the same sales order instead of being cancelled.
        self._sanity_check()
        self.with_context(isl_trip_action=True, cancel_backorder=False)._action_done()
        if self.batch_id != batch:
            # standard batch transfers drop a transfer that gets a backorder while others are open
            self.with_context(isl_trip_action=True).batch_id = batch
        if self.state != 'done':
            raise UserError(self.env._("%s could not be validated (check its quantities).", self.name))
        remaining = self.backorder_ids.filtered(lambda p: p.state not in ('done', 'cancel'))
        self.write({'isl_delivery_status': 'partial', 'isl_not_delivered_reason': reason})
        returns = self.env['stock.picking']
        for backorder in remaining:
            backorder.with_context(isl_trip_action=True).write({
                'batch_id': False, 'isl_delivery_status': 'pending', 'isl_not_delivered_reason': reason,
                'user_id': self.user_id.id, 'isl_last_trip_id': batch.id})
            returns |= backorder._isl_return_to_output(reason, trip=batch)
            batch.isl_undelivered_picking_ids = [Command.link(backorder.id)]
        self.message_post(body=self.env._(
            "Partially delivered (%(reason)s). Remaining goods returned to Output (%(returns)s); "
            "remaining delivery %(remaining)s can go on another trip.",
            reason=reason, returns=", ".join(returns.mapped('name')),
            remaining=", ".join(remaining.mapped('name'))))
        return True

    def _isl_check_trip_change(self, batch_id):
        """Only delivery orders to customers join a trip, while still to be delivered. A delivery leaves a
        trip only while that trip is Draft (standard batch transfers would move it silently and cancel the
        emptied trip)."""
        new_batch = self.env['stock.picking.batch'].browse(batch_id)
        for picking in self.filtered(lambda p: p.batch_id != new_batch):
            if picking.batch_id and picking.batch_id._isl_is_trip() and picking.batch_id.isl_trip_status not in ('draft', 'cancel'):
                raise UserError(self.env._(
                    "%(delivery)s is on trip %(trip)s (%(status)s). It can only leave a trip in Draft.",
                    delivery=picking.name, trip=picking.batch_id.name,
                    status=dict(picking.batch_id._fields['isl_trip_status']._description_selection(self.env))[picking.batch_id.isl_trip_status]))
            if new_batch and new_batch._isl_is_trip():
                if not picking._isl_is_customer_delivery():
                    raise UserError(self.env._("%s is not a delivery order: only delivery orders go on a trip.", picking.name))
                if picking.state in ('done', 'cancel') or picking.isl_delivery_status in ('delivered', 'partial'):
                    raise UserError(self.env._("%s is already delivered: it cannot be added to a trip.", picking.name))

    def _isl_check_in_transit(self, allow_recorded=False):
        for picking in self:
            if picking.state in ('done', 'cancel') or (not allow_recorded and picking.isl_delivery_status != 'pending'):
                raise UserError(self.env._("%s is not a pending delivery.", picking.name))
            if picking.batch_id.isl_trip_status != 'in_transit':
                raise UserError(self.env._("Delivery completion is recorded once the trip of %s is In Transit.", picking.name))

    def _isl_can_cancel_to_stock(self):
        """Delivery back from a trip (Not Delivered / remainder of a partial), waiting in the warehouse."""
        self.ensure_one()
        return bool(self.isl_last_trip_id and self._isl_is_customer_delivery()
                    and self.state not in ('done', 'cancel')
                    and self.location_id.usage == 'internal'
                    and (not self.batch_id or self.batch_id.isl_trip_status in ('draft', 'cancel')))

    def action_isl_cancel_to_stock(self):
        self.ensure_one()
        if not self._isl_can_cancel_to_stock():
            raise UserError(self.env._(
                "%s can be cancelled here only when it came back from a trip and is waiting in the warehouse "
                "(not on another trip).", self.name))
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Cancel & Return to Stock: %s", self.name),
            'res_model': 'isl.delivery.cancel.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_picking_id': self.id},
        }

    def _isl_cancel_and_return_to_stock(self, reason):
        """Cancel the delivery order and return its goods Output -> Stock (standard return of the Pick)."""
        self.ensure_one()
        if not self._isl_can_cancel_to_stock():
            raise UserError(self.env._("%s cannot be cancelled and returned to stock.", self.name))
        moves = self.move_ids.filtered(lambda m: m.state not in ('done', 'cancel'))
        pick_type = self.picking_type_id.warehouse_id.pick_type_id
        to_return = {}   # pick move -> quantity going back to stock
        for move in moves:
            needed = move.product_qty
            pick_moves = move.sale_line_id.move_ids.filtered(
                lambda m: m.state == 'done' and m.picking_type_id == pick_type and m.product_id == move.product_id)
            for pick_move in pick_moves:
                returned = sum(pick_move.returned_move_ids.filtered(lambda r: r.state != 'cancel').mapped('product_qty'))
                free = pick_move.product_qty - returned - to_return.get(pick_move, 0.0)
                qty = min(free, needed)
                if qty > 0:
                    to_return[pick_move] = to_return.get(pick_move, 0.0) + qty
                    needed -= qty
                if move.product_uom.is_zero(needed):
                    break
        self.do_unreserve()
        self.with_context(isl_trip_action=True).action_cancel()
        returns = self.env['stock.picking']
        for pick in self.env['stock.move'].concat(*to_return).picking_id:
            wizard = self.env['stock.return.picking'].with_context(
                active_id=pick.id, active_ids=pick.ids, active_model='stock.picking').create(
                {'isl_return_reason': self.env._("%(delivery)s cancelled: %(reason)s", delivery=self.name, reason=reason)})
            for line in wizard.product_return_moves:
                line.quantity = line.move_id.product_uom._compute_quantity(
                    to_return.get(line.move_id, 0.0), line.move_id.product_uom) if line.move_id in to_return else 0.0
            returned = self.env['stock.picking'].browse(wizard.action_create_returns()['res_id'])
            returned.write({'origin': '%s · %s' % (self.name, returned.origin), 'isl_last_trip_id': self.isl_last_trip_id.id})
            returned.action_assign()
            returned._isl_validate_for_trip()
            returns |= returned
        body = self.env._("Delivery cancelled (%(reason)s): goods returned to Stock (%(returns)s).",
                          reason=reason, returns=", ".join(returns.mapped('name')) or "-")
        self.write({'isl_not_delivered_reason': reason})
        self.message_post(body=body)
        self.sale_id.message_post(body=self.env._("%(delivery)s: %(body)s", delivery=self.name, body=body))
        self.isl_last_trip_id.message_post(body=self.env._("%(delivery)s: %(body)s", delivery=self.name, body=body))
        return returns

    def _isl_apply_trip_result(self):
        """End Trip: apply the recorded delivery result of each stop to stock.
        Fully delivered -> validated; partially -> delivered part validated, rest back to Output in a
        remainder delivery; not delivered -> goods back to Output (SAL-FR-019 / SAL-BR-036)."""
        for picking in self.filtered(lambda p: p.state not in ('done', 'cancel')):
            moves = picking.move_ids.filtered(lambda m: m.state not in ('done', 'cancel'))
            status = picking.isl_delivery_status
            if status == 'delivered':
                picking._isl_deliver({move: move.product_uom_qty for move in moves})
            elif status == 'partial':
                picking._isl_deliver({move: move.isl_trip_delivered_qty for move in moves},
                                     picking.isl_not_delivered_reason)
            elif status == 'not_delivered' and picking.location_id.usage == 'transit':
                returns = picking._isl_return_to_output(picking.isl_not_delivered_reason)
                picking.message_post(body=self.env._(
                    "Not delivered (%(reason)s): goods returned to Output (%(returns)s).",
                    reason=picking.isl_not_delivered_reason, returns=", ".join(returns.mapped('name')) or "-"))
            picking._isl_update_consignment_accepted()

    def action_isl_open_delivered(self):
        """Delivered on the trip: quantities delivered and delivery documents."""
        self.ensure_one()
        self._isl_check_in_transit()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Record Delivery: %s", self.name),
            'res_model': 'isl.trip.delivery.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_picking_id': self.id},
        }

    def action_isl_stop_details(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Stop Details: %s", self.name),
            'res_model': 'stock.picking',
            'res_id': self.id,
            'view_mode': 'form',
            'views': [(self.env.ref('isl_bib_sales.view_picking_form_isl_stop_details').id, 'form')],
            'target': 'new',
        }

    def _isl_trip_documents(self):
        """(report xmlid or False, records or attachments) of the delivery's documents, print order:
        customer invoice (or consignment invoice), Mushok 6.3, Mushok 6.5 (consignment), customer PO."""
        self.ensure_one()
        documents = []
        invoice = self.isl_invoice_id
        if invoice.isl_invoice_status in ('ready', 'verified', 'posted'):
            documents.append(('account.account_invoices', invoice))
        if invoice.isl_invoice_status in ('ready', 'verified', 'posted') and invoice.isl_mushok_state in ('generated', 'regenerated'):
            documents.append(('isl_bib_sales.action_report_isl_mushok_63', invoice))
        order = self.sale_id
        if order.isl_order_type == 'consignment' and order.state == 'sale':
            documents.append(('isl_bib_sales.action_report_isl_consignment_invoice', order))
        if order.isl_order_type == 'consignment' and order.isl_mushok_state != 'not_generated':
            documents.append(('isl_bib_sales.action_report_isl_mushok_63_consignment', order))
        if order.isl_order_type == 'consignment' and order.isl_mushok65_state != 'not_generated':
            documents.append(('isl_bib_sales.action_report_isl_mushok_65', order))
        po_files = order.isl_po_attachment_ids.filtered(
            lambda a: a.mimetype == 'application/pdf' or (a.mimetype or '').startswith('image/'))
        if po_files:
            documents.append((False, po_files))
        return documents

    def action_isl_print_trip_documents(self):
        self.ensure_one()
        trip = self.batch_id or self.isl_last_trip_id
        if trip.isl_trip_status not in ('scheduled', 'in_transit', 'completed'):
            raise UserError(self.env._("Documents of %s are printed once its trip is approved (Scheduled).", self.name))
        if not self._isl_trip_documents():
            raise UserError(self.env._(
                "%s has no document to print yet (invoice, Mushok or customer PO).", self.name))
        names = []
        for report, records in self._isl_trip_documents():
            if report == 'account.account_invoices':
                names.append(self.env._("Invoice %s", records.name))
            elif report == 'isl_bib_sales.action_report_isl_consignment_invoice':
                names.append(self.env._("Consignment Invoice %s", records.name))
            elif report == 'isl_bib_sales.action_report_isl_mushok_65':
                names.append(self.env._("Mushok 6.5 %s", records.isl_mushok65_number or ''))
            elif report:
                names.append(self.env._("Mushok 6.3 %s", records.isl_mushok_number or ''))
            else:
                names.append(self.env._("Customer PO (%s file(s))", len(records)))
        self.isl_documents_printed = fields.Datetime.now()
        self.message_post(body=self.env._("Trip documents printed: %s", ", ".join(names)))
        return {
            'type': 'ir.actions.act_url',
            'url': '/isl_bib_sales/trip_documents/%s' % self.id,
            'target': 'new',
        }
