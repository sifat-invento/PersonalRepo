from odoo import api, models
from odoo.exceptions import UserError

# Lines of a Verified customer invoice: only the quantity changes (lines can still be removed)
ISL_VERIFIED_LOCKED_LINE_FIELDS = {
    'product_id', 'name', 'account_id', 'analytic_distribution', 'product_uom_id', 'price_unit', 'discount',
    'tax_ids', 'sequence',
}


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    def _get_computed_taxes(self):
        taxes = super()._get_computed_taxes()
        # SAL-BR-004: on customer invoices the customer's declared VAT replaces the product tax.
        move = self.move_id
        if self.product_id and move.is_sale_document(include_receipts=True):
            customer_tax = move.partner_id.commercial_partner_id.with_company(move.company_id).isl_sale_tax_id
            if customer_tax:
                return move.fiscal_position_id.map_tax(customer_tax)
        return taxes

    # Mushok 6.3 shows these values: changing them after the challan was generated makes it outdated
    _ISL_MUSHOK_FIELDS = {'product_id', 'quantity', 'price_unit', 'discount', 'tax_ids', 'product_uom_id'}

    def _isl_flag_mushok(self, moves=None):
        moves = (moves if moves is not None else self.move_id).filtered(
            lambda m: m.move_type == 'out_invoice' and m.isl_mushok_state in ('generated', 'regenerated'))
        if moves:
            moves.write({'isl_mushok_state': 'to_regenerate'})

    def _isl_verified_user_lines(self):
        return self.filtered(lambda l: l.move_id.isl_invoice_status == 'verified'
                             and l.display_type in ('product', 'line_section', 'line_subsection', 'line_note'))

    def _isl_raise_verified(self):
        raise UserError(self.env._(
            "%s is Verified: only the quantities can be changed. Reset it to draft to change anything else.",
            self.move_id[:1].name))

    def write(self, vals):
        changed = self.filtered(lambda l: l.display_type == 'product') if self._ISL_MUSHOK_FIELDS & vals.keys() else self.browse()
        locked = self.browse()
        if not self.env.context.get('isl_skip_lock') and ISL_VERIFIED_LOCKED_LINE_FIELDS & vals.keys():
            locked = self._isl_verified_user_lines()
        before = {line: {f: line[f] for f in ISL_VERIFIED_LOCKED_LINE_FIELDS & vals.keys()} for line in locked}
        res = super().write(vals)
        for line, values in before.items():
            if any(line[f] != value for f, value in values.items()):
                line._isl_raise_verified()
        if changed:
            changed._isl_flag_mushok()
        return res

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        if not self.env.context.get('isl_skip_lock') and lines._isl_verified_user_lines():
            lines._isl_verified_user_lines()._isl_raise_verified()
        lines.filtered(lambda l: l.display_type == 'product')._isl_flag_mushok()
        return lines

    def unlink(self):
        moves = self.filtered(lambda l: l.display_type == 'product').move_id
        res = super().unlink()
        self.env['account.move.line']._isl_flag_mushok(moves.exists())
        return res
