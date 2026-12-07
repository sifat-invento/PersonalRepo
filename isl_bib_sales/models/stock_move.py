from odoo import api, fields, models


class StockMove(models.Model):
    _inherit = 'stock.move'

    # Trip delivery result recorded on the stop; applied to stock at End Trip
    isl_trip_delivered_qty = fields.Float(string="Recorded Delivered Qty", digits='Product Unit', copy=False)
    # Stop Details: what this stop carried, delivered and left (partial remainder or not delivered)
    isl_stop_qty = fields.Float(string="Trip Qty", digits='Product Unit', compute='_compute_isl_stop_qty')
    isl_stop_delivered_qty = fields.Float(string="Delivered", digits='Product Unit', compute='_compute_isl_stop_qty')
    isl_stop_remaining_qty = fields.Float(string="Remaining", digits='Product Unit', compute='_compute_isl_stop_qty')

    @api.depends('product_uom_qty', 'quantity', 'state', 'picking_id.backorder_ids.move_ids.product_uom_qty')
    def _compute_isl_stop_qty(self):
        for move in self:
            # a partial delivery moved its undelivered part to a remainder delivery (backorder)
            split = move.picking_id.backorder_ids.move_ids.filtered(
                lambda m: m.product_id == move.product_id and m.sale_line_id == move.sale_line_id)
            remaining_split = sum(split.mapped(lambda m: m.product_uom._compute_quantity(m.product_uom_qty, move.product_uom)))
            delivered = move.quantity if move.state == 'done' else 0.0
            move.isl_stop_qty = move.product_uom_qty + remaining_split
            move.isl_stop_delivered_qty = delivered
            move.isl_stop_remaining_qty = move.isl_stop_qty - delivered

    @api.model_create_multi
    def create(self, vals_list):
        # Consignment order goods (including the Ship step created after Pick) go to the partner's
        # consignment location instead of the customer location: they remain BIB stock.
        SaleLine = self.env['sale.order.line']
        Location = self.env['stock.location']
        for vals in vals_list:
            if not vals.get('sale_line_id') or not vals.get('location_dest_id'):
                continue
            order = SaleLine.browse(vals['sale_line_id']).order_id
            if order.isl_order_type != 'consignment':
                continue
            target = order.partner_id.commercial_partner_id.isl_consignment_location_id
            if target and Location.browse(vals['location_dest_id']).usage == 'customer':
                vals['location_dest_id'] = target.id
                vals['location_final_id'] = target.id
        return super().create(vals_list)
