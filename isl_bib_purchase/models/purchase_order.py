from odoo import api, models
from odoo.exceptions import UserError


class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    @api.model_create_multi
    def create(self, vals_list):
        orders = super().create(vals_list)
        orders._isl_mark_vendors()
        return orders

    def write(self, vals):
        res = super().write(vals)
        if 'partner_id' in vals:
            self._isl_mark_vendors()
        return res

    def _isl_mark_vendors(self):
        # A contact becomes a vendor (and gets its Vendor Code) with its first purchase order,
        # not only with its first posted bill as in standard Odoo.
        partners = self.partner_id.commercial_partner_id.filtered(lambda p: not p.supplier_rank)
        if partners:
            partners._increase_rank('supplier_rank')

    def button_confirm(self):
        # PUR-FR-008: the vendor master must be complete before a PO is confirmed.
        for order in self:
            missing = order.partner_id.commercial_partner_id._isl_missing_master_fields()
            if missing:
                raise UserError(self.env._(
                    "Complete vendor %(vendor)s before confirming %(order)s. Missing: %(fields)s.",
                    vendor=order.partner_id.commercial_partner_id.display_name,
                    order=order.name, fields=", ".join(missing)))
            # PUR-FR-008: Unit Price is mandatory. Zero is accepted only for zero-cost products:
            # tester / sample SKUs are kept at zero value (INV-BR-040).
            free_lines = order.order_line.filtered(
                lambda l: not l.display_type and l.product_id and (
                    l.price_unit < 0 or (l.price_unit == 0 and l.product_id.standard_price)))
            if free_lines:
                raise UserError(self.env._(
                    "Enter a Unit Price for: %s. Zero price is accepted only for zero-cost (tester / sample) products.",
                    ", ".join(free_lines.product_id.mapped('display_name'))))
        return super().button_confirm()

    def button_cancel(self):
        # PUR-FR-023 / PUR-BR-024: received goods are reversed through a Return, not by cancelling the PO.
        received = self.filtered(lambda o: any(
            p.state == 'done' and p.picking_type_code == 'incoming' for p in o.picking_ids))
        if received:
            raise UserError(self.env._(
                "%s already has received goods. Return the goods from the receipt instead of cancelling the order.",
                ", ".join(received.mapped('name'))))
        return super().button_cancel()
