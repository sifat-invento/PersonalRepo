from odoo import fields, models
from odoo.exceptions import UserError


class StockReturnPicking(models.TransientModel):
    _inherit = 'stock.return.picking'

    isl_return_reason = fields.Text(string="Return Reason")

    def _create_return(self):
        # SAL-BR-043 / SAL-FR-023: a product return must state its reason.
        if not (self.isl_return_reason or '').strip():
            raise UserError(self.env._("Enter the Return Reason."))
        return super()._create_return()

    def _prepare_picking_default_values_based_on(self, picking):
        vals = super()._prepare_picking_default_values_based_on(picking)
        vals['isl_return_reason'] = self.isl_return_reason
        return vals
