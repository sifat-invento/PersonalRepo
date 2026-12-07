from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare

LOCKED_FIELDS = {'product_id', 'product_template_id', 'product_uom_id', 'product_uom_qty', 'price_unit', 'discount'}


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    isl_default_code = fields.Char(related='product_id.default_code', string="SKU")
    isl_barcode = fields.Char(related='product_id.barcode', string="Barcode")
    isl_partner_sku = fields.Char(
        string="Partner SKU", compute='_compute_isl_partner_sku', store=True, readonly=False)
    isl_available_qty = fields.Float(
        string="Available Qty", compute='_compute_isl_available_qty', digits='Product Unit',
        help="Free-to-use quantity in the order's warehouse, minus quantities requisitioned by other orders.")
    isl_requested_qty = fields.Float(
        string="Requested Qty", copy=False, readonly=True, digits='Product Unit',
        help="Quantity requested by Sales when the order was submitted; Operations may accept less.")
    isl_mrp_price = fields.Float(
        string="Sale Price (MRP)", compute='_compute_isl_mrp_price', store=True, readonly=False,
        digits='Product Price', help="Default selling price of the product; the Unit Price is the Trade Price (TP).")

    # Consignment (Sales BRD 5.6, 5.9.2)
    isl_dispatched_qty = fields.Float(
        string="Dispatched Qty", compute='_compute_isl_consignment_qty', digits='Product Unit',
        help="Quantity delivered into the partner's consignment location, less goods returned from it.")
    isl_accepted_qty = fields.Float(
        string="Accepted Qty", copy=False, digits='Product Unit',
        help="Quantity the partner actually accepted; the Consignment Invoice is printed with this quantity.")

    @api.depends('move_ids.state', 'move_ids.quantity', 'qty_delivered', 'order_id.isl_order_type')
    def _compute_isl_consignment_qty(self):
        for line in self:
            location = line.order_id.partner_id.commercial_partner_id.isl_consignment_location_id
            if line.order_id.isl_order_type != 'consignment' or not location:
                line.isl_dispatched_qty = 0.0
                continue
            done = line.move_ids.filtered(lambda m: m.state == 'done' and m.product_id == line.product_id)
            dispatched = sum(m.product_uom._compute_quantity(m.quantity, line.product_uom_id)
                             for m in done if m.location_dest_id == location)
            returned = sum(m.product_uom._compute_quantity(m.quantity, line.product_uom_id)
                           for m in done if m.location_id == location and m.origin_returned_move_id)
            line.isl_dispatched_qty = dispatched - returned

    @api.depends('product_id', 'order_id.partner_id', 'order_id.partner_id.isl_partner_group_id')
    def _compute_isl_partner_sku(self):
        lines = self.filtered('product_id')
        (self - lines).isl_partner_sku = False
        partners = lines.order_id.partner_id.commercial_partner_id
        codes = self.env['isl.product.partner.code'].search([
            ('product_tmpl_id', 'in', lines.product_id.product_tmpl_id.ids),
            '|', ('partner_id', 'in', partners.ids),
            ('partner_group_id', 'in', partners.isl_partner_group_id.ids),
        ])
        partner_map = {(c.product_tmpl_id.id, c.partner_id.id): c.code for c in codes if c.partner_id}
        group_map = {(c.product_tmpl_id.id, c.partner_group_id.id): c.code for c in codes if c.partner_group_id}
        for line in lines:
            tmpl_id = line.product_id.product_tmpl_id.id
            partner = line.order_id.partner_id.commercial_partner_id
            line.isl_partner_sku = (
                partner_map.get((tmpl_id, partner.id))
                or group_map.get((tmpl_id, partner.isl_partner_group_id.id), False))

    @api.depends('product_id', 'warehouse_id', 'order_id.isl_req_state')
    def _compute_isl_available_qty(self):
        lines = self.filtered(lambda l: l.product_id.is_storable)
        (self - lines).isl_available_qty = 0.0
        if not lines:
            return
        requisitioned = self._isl_requisitioned_by_order(lines.product_id)
        for line in lines:
            scope, ctx = line.order_id._isl_stock_scope()
            free = line.product_id.with_context(**ctx).free_qty
            others = sum(
                qty for (product_id, line_scope, order_id), qty in requisitioned.items()
                if product_id == line.product_id.id and line_scope == scope and order_id != line.order_id.id)
            line.isl_available_qty = free - others

    @api.model
    def _isl_requisitioned_by_order(self, products, warehouses=None):
        """{(product_id, stock scope, order_id): qty in product UoM} for orders In Review or In Requisition.
        The stock scope is ('warehouse', id) or ('location', id) for sales from a consignment location."""
        domain = [
            ('order_id.isl_req_state', 'in', ('in_review', 'requisition')),
            ('state', 'in', ('draft', 'sent')),
            ('display_type', '=', False),
            ('product_id', 'in', products.ids),
        ]
        if warehouses:
            domain.append(('warehouse_id', 'in', warehouses.ids))
        result = defaultdict(float)
        for line in self.sudo().search(domain):
            qty = line.product_uom_id._compute_quantity(line.product_uom_qty, line.product_id.uom_id)
            result[(line.product_id.id, line.order_id._isl_stock_scope()[0], line.order_id.id)] += qty
        return result

    def _action_launch_stock_rule(self, *, previous_product_uom_qty=False):
        """Sales to a consignment partner are delivered from the partner's consignment location."""
        consignment = self.filtered(lambda l: l.order_id._isl_consignment_source() and l.state == 'sale'
                                    and not l.order_id.locked and l.product_id.type == 'consu')
        res = super(SaleOrderLine, self - consignment)._action_launch_stock_rule(
            previous_product_uom_qty=previous_product_uom_qty)
        for order in consignment.order_id:
            location = order._isl_consignment_source()
            move_vals = []
            for line in consignment.filtered(lambda l: l.order_id == order):
                qty = line.product_uom_qty - line._get_qty_procurement(previous_product_uom_qty)
                if float_compare(qty, 0, precision_rounding=line.product_uom_id.rounding) <= 0:
                    continue
                move_vals.append({
                    'product_id': line.product_id.id,
                    'product_uom_qty': qty,
                    'product_uom': line.product_uom_id.id,
                    'location_id': location.id,
                    'location_dest_id': order.partner_shipping_id.property_stock_customer.id,
                    'sale_line_id': line.id,
                    'origin': order.name,
                    'partner_id': order.partner_shipping_id.id,
                    'company_id': order.company_id.id,
                })
            if not move_vals:
                continue
            if not order.stock_reference_ids:
                self.env['stock.reference'].create(consignment.filtered(lambda l: l.order_id == order)[:1]._prepare_reference_vals())
            picking = order.picking_ids.filtered(lambda p: p.state not in ('done', 'cancel') and p.location_id == location)[:1]
            if not picking:
                picking = self.env['stock.picking'].create({
                    'picking_type_id': order.warehouse_id.out_type_id.id,
                    'partner_id': order.partner_shipping_id.id,
                    'location_id': location.id,
                    'location_dest_id': order.partner_shipping_id.property_stock_customer.id,
                    'origin': order.name,
                    'sale_id': order.id,
                    'company_id': order.company_id.id,
                })
            for vals in move_vals:
                vals['picking_id'] = picking.id
                vals['reference_ids'] = [(6, 0, order.stock_reference_ids.ids)]
            self.env['stock.move'].create(move_vals)
            picking.action_confirm()
            picking.action_assign()
        return res

    # ------------------------------------------------------------------
    # Line lock while the order is under review / requisition
    # ------------------------------------------------------------------
    def write(self, vals):
        if not self.env.context.get('isl_skip_lock') and LOCKED_FIELDS & vals.keys():
            self._isl_check_line_edit(vals)
        return super().write(vals)

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.context.get('isl_skip_lock'):
            orders = self.env['sale.order'].browse([
                v.get('order_id') for v in vals_list if v.get('order_id') and not v.get('is_reward_line')])
            if orders.filtered(lambda o: o.state in ('draft', 'sent') and o.isl_req_state != 'draft'):
                raise UserError(self.env._("Lines cannot be added while the order is under review. Use Back to Draft first."))
        return super().create(vals_list)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_under_review(self):
        user_lines = self.filtered(lambda l: not getattr(l, 'is_reward_line', False))
        if user_lines.order_id.filtered(lambda o: o.state in ('draft', 'sent') and o.isl_req_state != 'draft'):
            raise UserError(self.env._("Lines cannot be removed while the order is under review. Use Back to Draft first."))

    def _isl_check_line_edit(self, vals):
        user = self.env.user
        # Promotion reward lines are maintained by the loyalty engine, not by users.
        for line in self.filtered(lambda l: l.order_id.state in ('draft', 'sent') and l.order_id.isl_req_state != 'draft'
                                  and not getattr(l, 'is_reward_line', False)):
            stage = line.order_id.isl_req_state
            changed = {f for f in LOCKED_FIELDS & vals.keys() if line[f] != vals[f] and not (
                hasattr(line[f], 'id') and line[f].id == vals[f])}
            if not changed:
                continue
            if stage == 'in_review':
                # SAL-FR-010: the Margin Approver may amend the Sale / Trade Price.
                if changed - {'price_unit', 'discount'} or not user.has_group('isl_bib_sales.group_isl_margin_approver'):
                    raise UserError(self.env._("Under margin review only the price can be changed, by a Margin Approver."))
            elif stage == 'requisition':
                # Operations accepts the requested quantity or less.
                if changed - {'product_uom_qty'} or not user.has_group('isl_bib_sales.group_isl_sales_operations'):
                    raise UserError(self.env._("In requisition only Sales Operations can change the accepted quantity."))
                if float_compare(vals['product_uom_qty'], line.isl_requested_qty or 0.0,
                                 precision_rounding=line.product_uom_id.rounding or 0.01) > 0:
                    raise UserError(self.env._(
                        "Accepted quantity for %(product)s cannot exceed the requested %(qty)s.",
                        product=line.product_id.display_name, qty=line.isl_requested_qty))

    @api.depends('product_id')
    def _compute_isl_mrp_price(self):
        for line in self:
            line.isl_mrp_price = line.product_id.lst_price

    @api.depends('product_id', 'company_id', 'order_id.partner_id')
    def _compute_tax_ids(self):
        super()._compute_tax_ids()
        # SAL-BR-004: the customer's declared VAT replaces the product tax.
        for line in self:
            if not line.product_id or line.display_type or line.product_type == 'combo':
                continue
            customer_tax = line.order_id.partner_id.commercial_partner_id.with_company(line.company_id).isl_sale_tax_id
            if customer_tax:
                line.tax_ids = line.order_id.fiscal_position_id.map_tax(customer_tax)

    @api.depends('qty_invoiced_posted')
    def _compute_invoice_status(self):
        super()._compute_invoice_status()
        # Fully Invoiced only once the invoices are posted: Draft / Ready / Verified invoices keep it To Invoice
        precision = self.env['decimal.precision'].precision_get('Product Unit')
        for line in self.filtered(lambda l: l.invoice_status == 'invoiced' and not l.is_downpayment and not l.display_type):
            if float_compare(line.qty_invoiced_posted, line.qty_invoiced, precision_digits=precision) < 0:
                line.invoice_status = 'to invoice'
