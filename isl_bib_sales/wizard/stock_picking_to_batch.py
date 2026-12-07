from odoo import models


class StockPickingToBatch(models.TransientModel):
    _inherit = 'stock.picking.to.batch'

    def attach_pickings(self):
        # a new batch takes every operation type of the selected transfers (standard: the first one only)
        if self.mode == 'new':
            pickings = self.env['stock.picking'].browse(self.env.context.get('active_ids'))
            if len(pickings.picking_type_id) > 1:
                return super(StockPickingToBatch, self.with_context(
                    isl_new_batch_types=pickings.picking_type_id.ids)).attach_pickings()
        return super().attach_pickings()
