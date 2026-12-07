from odoo import api, fields, models


class StockMoveLine(models.Model):
    _inherit = 'stock.move.line'

    isl_mfg_date = fields.Date(
        string="Manufacturing Date", compute='_compute_isl_mfg_date', store=True, readonly=False,
        help="Captured at receipt and copied to the new Lot/Batch.")

    @api.depends('lot_id.isl_mfg_date', 'quant_id')
    def _compute_isl_mfg_date(self):
        for line in self:
            lot = line.quant_id.lot_id or line.lot_id
            if lot:
                line.isl_mfg_date = lot.isl_mfg_date

    def _prepare_new_lot_vals(self):
        vals = super()._prepare_new_lot_vals()
        if self.isl_mfg_date:
            vals['isl_mfg_date'] = self.isl_mfg_date
        return vals
