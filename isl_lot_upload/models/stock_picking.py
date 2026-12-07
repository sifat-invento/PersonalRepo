from odoo import api, fields, models
from odoo.exceptions import UserError

from .lot_upload import ALLOWED_PICKING_STATES


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    lot_upload_ids = fields.One2many('isl.lot.upload', 'picking_id', string="Lot Uploads")
    lot_upload_count = fields.Integer(compute='_compute_lot_upload_count')
    can_upload_lots = fields.Boolean(compute='_compute_can_upload_lots')

    @api.depends('lot_upload_ids.state')
    def _compute_lot_upload_count(self):
        counts = dict(self.env['isl.lot.upload']._read_group(
            [('picking_id', 'in', self._origin.ids), ('state', '=', 'done')], ['picking_id'], ['__count']))
        for picking in self:
            picking.lot_upload_count = counts.get(picking._origin, 0)

    @api.depends('state', 'picking_type_code', 'move_ids.product_id', 'move_ids.state')
    def _compute_can_upload_lots(self):
        Upload = self.env['isl.lot.upload']
        for picking in self:
            picking.can_upload_lots = (
                picking.picking_type_code in ('incoming', 'outgoing')
                and picking.state in ALLOWED_PICKING_STATES
                and any(move.state not in ('done', 'cancel') and Upload._is_lot_product(move.product_id)
                        for move in picking.move_ids)
            )

    def action_upload_lots(self):
        self.ensure_one()
        if not self.can_upload_lots:
            raise UserError(self.env._(
                "Lots can be uploaded on a Waiting or Ready receipt or delivery that has a saleable "
                "Goods product tracked By Lots."))
        upload = self.env['isl.lot.upload'].create({'picking_id': self.id})
        return upload._action_open_dialog()

    def action_view_lot_uploads(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('isl_lot_upload.action_isl_lot_upload')
        action['domain'] = [('picking_id', '=', self.id)]
        action['context'] = {'search_default_done': 1}
        return action

    def _lot_label_move_lines(self):
        return self.move_line_ids.filtered(lambda ml: ml.lot_id or ml.lot_name)

    def action_print_lot_labels(self):
        if not self._lot_label_move_lines():
            raise UserError(self.env._("There is no lot on this transfer to print."))
        return self.env.ref('isl_lot_upload.action_report_picking_lot_label').report_action(self)


class StockMove(models.Model):
    _inherit = 'stock.move'

    can_import_lots = fields.Boolean(compute='_compute_can_import_lots')

    @api.depends('state', 'product_id', 'picking_id.state', 'picking_id.picking_type_code')
    def _compute_can_import_lots(self):
        Upload = self.env['isl.lot.upload']
        for move in self:
            move.can_import_lots = bool(
                move.picking_id
                and move.picking_id.picking_type_code in ('incoming', 'outgoing')
                and move.picking_id.state in ALLOWED_PICKING_STATES
                and move.state not in ('done', 'cancel')
                and Upload._is_lot_product(move.product_id)
            )

    def action_open_lot_import(self):
        self.ensure_one()
        if not self.can_import_lots:
            raise UserError(self.env._(
                "Lots can only be imported for a saleable Goods product tracked By Lots on a "
                "Waiting or Ready receipt or delivery."))
        upload = self.env['isl.lot.upload'].create({'picking_id': self.picking_id.id, 'move_id': self.id})
        return upload._action_open_dialog()
