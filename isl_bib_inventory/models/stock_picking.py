from odoo import fields, models
from odoo.exceptions import UserError


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    isl_return_reason = fields.Text(string="Return Reason", readonly=True, copy=False)

    def _sanity_check(self, separate_pickings=True):
        super()._sanity_check(separate_pickings=separate_pickings)
        # INV-BR-011: Manufacturing Date is mandatory for products tracking it, when lots are created.
        missing = self.move_line_ids.filtered(
            lambda ml: ml.picking_id.picking_type_id.use_create_lots
            and ml.product_id.isl_use_mfg_date
            and ml.product_id.tracking != 'none'
            and ml.quantity
            and ml.state not in ('done', 'cancel')
            and not ml.isl_mfg_date
        )
        if missing:
            raise UserError(self.env._(
                "Manufacturing Date is required for: %s",
                ", ".join(missing.product_id.mapped('display_name')),
            ))
