from odoo import api, fields, models, tools


class IslSalesAnalysis(models.Model):
    """Invoice-line based sales analysis for the Sales BRD 5.13 custom reports:
    Customer Gross to Net, Customer / Product Net Sales Margin, Product Sales Details.
    Gross is valued at the product's standard sales price (MRP); the difference to the invoiced
    price is the Price Change, line discounts are Customer Discount, negative invoice lines
    (promotions / global discounts) are Invoice Discount."""
    _name = 'isl.sales.analysis'
    _description = "Sales Analysis (Invoiced)"
    _auto = False
    _order = 'date desc, id desc'

    date = fields.Date(string="Invoice Date", readonly=True)
    move_id = fields.Many2one('account.move', string="Invoice", readonly=True)
    move_type = fields.Selection([('out_invoice', "Invoice"), ('out_refund', "Credit Note")], string="Type", readonly=True)
    sale_order_id = fields.Many2one('sale.order', string="Sales Order", readonly=True)
    partner_id = fields.Many2one('res.partner', string="Customer", readonly=True)
    customer_code = fields.Char(string="Customer ID", readonly=True)
    city = fields.Char(string="Customer Location", readonly=True)
    isl_customer_department_id = fields.Many2one('hr.department', string="Customer Department", readonly=True)
    isl_customer_group_id = fields.Many2one('isl.customer.group', string="Customer Group", readonly=True)
    isl_partner_group_id = fields.Many2one('isl.partner.group', string="Partner Group", readonly=True)
    product_id = fields.Many2one('product.product', string="Product", readonly=True)
    default_code = fields.Char(string="SKU", readonly=True)
    categ_id = fields.Many2one('product.category', string="Product Category", readonly=True)
    isl_brand_group_id = fields.Many2one('isl.brand.group', string="Brand Group", readonly=True)
    isl_brand_id = fields.Many2one('isl.brand', string="Brand", readonly=True)
    company_id = fields.Many2one('res.company', readonly=True)
    currency_id = fields.Many2one(related='company_id.currency_id')

    quantity = fields.Float(string="Qty", readonly=True, digits='Product Unit')
    qty_sold = fields.Float(string="Sales Qty", readonly=True, digits='Product Unit')
    qty_returned = fields.Float(string="Return Qty", readonly=True, digits='Product Unit')
    price_unit = fields.Float(string="Net Price", readonly=True, digits='Product Price', aggregator=None)
    gross_sales = fields.Monetary(string="Gross Sales Amount", readonly=True)
    price_change = fields.Monetary(string="Price Change Amount", readonly=True)
    customer_discount = fields.Monetary(string="Customer Discount Amount", readonly=True)
    invoice_discount = fields.Monetary(string="Invoice Discount Amount", readonly=True)
    sales_amount = fields.Monetary(string="Sales Amount", readonly=True)
    return_amount = fields.Monetary(string="Sales Return Amount", readonly=True)
    net_sales = fields.Monetary(string="Net Invoice Sales Amount", readonly=True)
    total_amount = fields.Monetary(string="Total Amount", readonly=True)
    sales_cost = fields.Monetary(string="Sales Cost", readonly=True)
    return_cost = fields.Monetary(string="Return Cost", readonly=True)
    margin = fields.Monetary(string="Margin Amount", readonly=True)
    ns_percent = fields.Float(string="NS %", readonly=True, aggregator="sum")
    margin_percent = fields.Float(string="Margin %", readonly=True, aggregator="sum")

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute(f"""
            CREATE OR REPLACE VIEW {self._table} AS (
                WITH base AS (
                    SELECT aml.id,
                           am.invoice_date AS date,
                           am.id AS move_id,
                           am.move_type,
                           (SELECT min(sol.order_id) FROM sale_order_line_invoice_rel rel
                              JOIN sale_order_line sol ON sol.id = rel.order_line_id
                             WHERE rel.invoice_line_id = aml.id) AS sale_order_id,
                           (SELECT min(sol.purchase_price) FROM sale_order_line_invoice_rel rel
                              JOIN sale_order_line sol ON sol.id = rel.order_line_id
                             WHERE rel.invoice_line_id = aml.id) AS so_cost,
                           cp.id AS partner_id,
                           cp.isl_customer_code AS customer_code,
                           cp.city,
                           cp.isl_customer_department_id,
                           cp.isl_customer_group_id,
                           cp.isl_partner_group_id,
                           aml.product_id,
                           p.default_code,
                           t.categ_id,
                           t.isl_brand_group_id,
                           t.isl_brand_id,
                           am.company_id,
                           CASE WHEN am.move_type = 'out_refund' THEN -1 ELSE 1 END AS sign,
                           aml.quantity,
                           aml.price_unit,
                           COALESCE(aml.discount, 0) AS discount,
                           aml.price_subtotal,
                           COALESCE(NULLIF(t.list_price, 0), aml.price_unit) AS std_price,
                           COALESCE((p.standard_price ->> am.company_id::text)::numeric, 0) AS product_cost
                      FROM account_move_line aml
                      JOIN account_move am ON am.id = aml.move_id
                      JOIN res_partner pa ON pa.id = am.partner_id
                      JOIN res_partner cp ON cp.id = COALESCE(pa.commercial_partner_id, pa.id)
                      LEFT JOIN product_product p ON p.id = aml.product_id
                      LEFT JOIN product_template t ON t.id = p.product_tmpl_id
                     WHERE am.state = 'posted'
                       AND am.move_type IN ('out_invoice', 'out_refund')
                       AND aml.display_type = 'product'
                )
                SELECT id, date, move_id, move_type, sale_order_id, partner_id, customer_code, city,
                       isl_customer_department_id, isl_customer_group_id, isl_partner_group_id,
                       product_id, default_code, categ_id, isl_brand_group_id, isl_brand_id, company_id,
                       sign * quantity AS quantity,
                       CASE WHEN sign = 1 THEN quantity ELSE 0 END AS qty_sold,
                       CASE WHEN sign = -1 THEN quantity ELSE 0 END AS qty_returned,
                       price_unit * (1 - discount / 100.0) AS price_unit,
                       CASE WHEN sign = 1 AND price_unit > 0 THEN quantity * std_price ELSE 0 END AS gross_sales,
                       CASE WHEN sign = 1 AND price_unit > 0 THEN quantity * (std_price - price_unit) ELSE 0 END AS price_change,
                       CASE WHEN sign = 1 AND price_unit > 0 THEN quantity * price_unit * discount / 100.0 ELSE 0 END AS customer_discount,
                       CASE WHEN sign = 1 AND price_subtotal < 0 THEN -price_subtotal ELSE 0 END AS invoice_discount,
                       CASE WHEN sign = 1 AND price_subtotal > 0 THEN price_subtotal ELSE 0 END AS sales_amount,
                       CASE WHEN sign = -1 THEN price_subtotal ELSE 0 END AS return_amount,
                       sign * price_subtotal AS net_sales,
                       sign * price_subtotal AS total_amount,
                       CASE WHEN sign = 1 THEN quantity * COALESCE(so_cost, product_cost) ELSE 0 END AS sales_cost,
                       CASE WHEN sign = -1 THEN quantity * COALESCE(so_cost, product_cost) ELSE 0 END AS return_cost,
                       sign * (price_subtotal - quantity * COALESCE(so_cost, product_cost)) AS margin,
                       CASE WHEN sign = 1 AND price_unit > 0 AND quantity * std_price <> 0
                            THEN 100.0 * price_subtotal / (quantity * std_price) ELSE 0 END AS ns_percent,
                       CASE WHEN price_subtotal <> 0
                            THEN 100.0 * (price_subtotal - quantity * COALESCE(so_cost, product_cost)) / price_subtotal ELSE 0 END AS margin_percent
                  FROM base
            )
        """)

    # Ratios must be recomputed on every grouping, never summed.
    _RATIOS = {
        'ns_percent': ('net_sales', 'gross_sales'),
        'margin_percent': ('margin', 'net_sales'),
    }

    def _isl_with_ratio_inputs(self, aggregates):
        aggregates = list(aggregates)
        for ratio, (num, den) in self._RATIOS.items():
            if any(a.split(':')[0] == ratio for a in aggregates):
                for f in (num, den):
                    if f'{f}:sum' not in aggregates:
                        aggregates.append(f'{f}:sum')
        return aggregates

    def _isl_fill_ratios(self, groups):
        for group in groups:
            for ratio, (num, den) in self._RATIOS.items():
                for key in [k for k in group if k.split(':')[0] == ratio]:
                    n, d = group.get(f'{num}:sum') or 0.0, group.get(f'{den}:sum') or 0.0
                    group[key] = 100.0 * n / d if d else 0.0
        return groups

    @api.model
    def formatted_read_group(self, domain, groupby=(), aggregates=(), having=(), offset=0, limit=None, order=None):
        groups = super().formatted_read_group(domain, groupby, self._isl_with_ratio_inputs(aggregates),
                                              having=having, offset=offset, limit=limit, order=order)
        return self._isl_fill_ratios(groups)

    @api.model
    def formatted_read_grouping_sets(self, domain, grouping_sets, aggregates=(), *, order=None):
        result = super().formatted_read_grouping_sets(domain, grouping_sets, self._isl_with_ratio_inputs(aggregates), order=order)
        for groups in result:
            self._isl_fill_ratios(groups)
        return result
