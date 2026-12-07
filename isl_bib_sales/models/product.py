from odoo import api, fields, models


class ProductProduct(models.Model):
    _inherit = 'product.product'

    isl_requisitioned_qty = fields.Float(
        string="Requisitioned", compute='_compute_isl_commitment', digits='Product Unit',
        help="Quantity on sales orders In Review or In Requisition (not yet confirmed).")
    isl_reserved_qty = fields.Float(
        string="Reserved", compute='_compute_isl_commitment', digits='Product Unit',
        help="On hand quantity reserved on confirmed deliveries.")
    isl_available_qty = fields.Float(
        string="Available", compute='_compute_isl_commitment', digits='Product Unit',
        help="Free to use minus requisitioned.")

    @api.depends_context('warehouse_id', 'search_warehouse')
    def _compute_isl_commitment(self):
        warehouses = self._isl_context_warehouses()
        requisitioned = self.env['sale.order.line']._isl_requisitioned_by_order(self, warehouses or None)
        for product in self:
            # warehouse stock only: sales from consignment locations do not use warehouse stock
            req = sum(qty for (product_id, scope, __), qty in requisitioned.items()
                      if product_id == product.id and scope[0] == 'warehouse')
            product.isl_reserved_qty = product.qty_available - product.free_qty
            product.isl_requisitioned_qty = req
            product.isl_available_qty = product.free_qty - req

    def _isl_context_warehouses(self):
        warehouse = self.env.context.get('warehouse_id') or self.env.context.get('search_warehouse')
        Warehouse = self.env['stock.warehouse']
        if not warehouse:
            return Warehouse
        if isinstance(warehouse, int):
            return Warehouse.browse(warehouse)
        if isinstance(warehouse, (list, tuple)):
            return Warehouse.browse([w for w in warehouse if isinstance(w, int)])
        return Warehouse.search([('name', 'ilike', warehouse)])
