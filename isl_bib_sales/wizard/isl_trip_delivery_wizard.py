from odoo import Command, api, fields, models
from odoo.exceptions import UserError

OUTCOMES = [
    ('delivered', "Fully Delivered"),
    ('partial', "Partially Delivered"),
    ('not_delivered', "Not Delivered"),
]


class IslTripDeliveryWizard(models.TransientModel):
    """Record Delivery on a trip stop: the result, quantities, reason and delivery documents.
    Save Result applies it to stock at once (validation, return to Output, remainder delivery)."""
    _name = 'isl.trip.delivery.wizard'
    _description = "Trip Delivery Result"

    picking_id = fields.Many2one('stock.picking', string="Delivery", required=True, readonly=True)
    partner_id = fields.Many2one(related='picking_id.partner_id')
    outcome = fields.Selection(OUTCOMES, string="Delivery Result")
    line_ids = fields.One2many('isl.trip.delivery.wizard.line', 'wizard_id', string="Products")
    attachment_ids = fields.Many2many('ir.attachment', string="Delivery Documents")
    reason = fields.Char(string="Reason")

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        picking = self.env['stock.picking'].browse(res.get('picking_id') or self.env.context.get('default_picking_id'))
        if not picking:
            return res
        status = picking.isl_delivery_status
        moves = picking.move_ids.filtered(lambda m: m.state not in ('done', 'cancel'))
        if 'line_ids' in fields_list:
            res['line_ids'] = [Command.create({
                'move_id': move.id, 'ordered_qty': move.product_uom_qty,
                'delivered_qty': (move.isl_trip_delivered_qty if status == 'partial'
                                  else 0.0 if status == 'not_delivered'
                                  else move.product_uom_qty),
            }) for move in moves]
        if status != 'pending':
            # editing an earlier entry
            res.update({'outcome': status, 'reason': picking.isl_not_delivered_reason})
            if 'attachment_ids' in fields_list:
                res['attachment_ids'] = [Command.set(picking.isl_attachment_ids.ids)]
        return res

    @api.onchange('outcome')
    def _onchange_outcome(self):
        for line in self.line_ids:
            if self.outcome == 'delivered':
                line.delivered_qty = line.ordered_qty
            elif self.outcome == 'not_delivered':
                line.delivered_qty = 0.0

    def action_confirm(self):
        self.ensure_one()
        picking = self.picking_id
        picking._isl_check_in_transit()
        if not self.outcome:
            raise UserError(self.env._("Choose the Delivery Result: Fully Delivered, Partially Delivered or Not Delivered."))
        for line in self.line_ids:
            uom = line.move_id.product_uom
            if uom.compare(line.delivered_qty, 0) < 0 or uom.compare(line.delivered_qty, line.ordered_qty) > 0:
                raise UserError(self.env._(
                    "Delivered quantity of %(product)s must be between 0 and %(qty)s.",
                    product=line.product_id.display_name, qty=line.ordered_qty))
        if self.outcome == 'delivered':
            quantities = {line.move_id: line.ordered_qty for line in self.line_ids}
        elif self.outcome == 'not_delivered':
            quantities = {line.move_id: 0.0 for line in self.line_ids}
        else:
            quantities = {line.move_id: line.delivered_qty for line in self.line_ids}
            short = any(line.move_id.product_uom.compare(line.delivered_qty, line.ordered_qty) < 0 for line in self.line_ids)
            some = any(not line.move_id.product_uom.is_zero(line.delivered_qty) for line in self.line_ids)
            if not short:
                raise UserError(self.env._("Every quantity is delivered in full: choose Fully Delivered."))
            if not some:
                raise UserError(self.env._("Nothing is delivered: choose Not Delivered."))
        if self.outcome != 'delivered' and not (self.reason or '').strip():
            raise UserError(self.env._("Enter the reason why %s was not fully delivered.", picking.name))
        if self.outcome != 'not_delivered' and not self.attachment_ids:
            raise UserError(self.env._("Attach the delivery documents (signed challan / proof of delivery)."))
        for move, qty in quantities.items():
            move.isl_trip_delivered_qty = qty
        picking.write({
            'isl_delivery_status': self.outcome,
            'isl_not_delivered_reason': self.reason if self.outcome != 'delivered' else False,
        })
        new_files = self.attachment_ids - picking.isl_attachment_ids
        if new_files:
            picking.isl_attachment_ids = [Command.link(attachment.id) for attachment in new_files]
        picking._isl_apply_trip_result()
        return True


class IslTripDeliveryWizardLine(models.TransientModel):
    _name = 'isl.trip.delivery.wizard.line'
    _description = "Trip Delivery Result Line"

    wizard_id = fields.Many2one('isl.trip.delivery.wizard', required=True, ondelete='cascade')
    move_id = fields.Many2one('stock.move', required=True, readonly=True)
    product_id = fields.Many2one(related='move_id.product_id')
    product_uom_id = fields.Many2one(related='move_id.product_uom', string="Unit")
    ordered_qty = fields.Float(string="Quantity", digits='Product Unit', readonly=True)
    delivered_qty = fields.Float(string="Delivered", digits='Product Unit')
    pending_qty = fields.Float(string="Pending", digits='Product Unit', compute='_compute_pending_qty',
                               help="Not delivered now: goes back to Output for another trip.")

    @api.depends('ordered_qty', 'delivered_qty')
    def _compute_pending_qty(self):
        for line in self:
            line.pending_qty = max(line.ordered_qty - line.delivered_qty, 0.0)
