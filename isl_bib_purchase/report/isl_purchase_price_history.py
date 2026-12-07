from odoo import fields, models, tools


class IslPurchasePriceHistory(models.Model):
    """SKU-wise purchase price history from confirmed purchase orders (Purchase BRD 5.9)."""
    _name = 'isl.purchase.price.history'
    _description = "SKU Purchase Price History"
    _auto = False
    _order = 'last_date desc'

    product_id = fields.Many2one('product.product', string="Product", readonly=True)
    default_code = fields.Char(string="SKU", readonly=True)
    barcode = fields.Char(readonly=True)
    categ_id = fields.Many2one('product.category', string="Product Category", readonly=True)
    isl_brand_group_id = fields.Many2one('isl.brand.group', string="Brand Group", readonly=True)
    isl_brand_id = fields.Many2one('isl.brand', string="Brand", readonly=True)
    company_id = fields.Many2one('res.company', readonly=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    first_date = fields.Datetime(string="First Purchase", readonly=True)
    first_cost = fields.Monetary(string="First Purchase Cost", readonly=True)
    last_date = fields.Datetime(string="Last Purchase", readonly=True)
    last_cost = fields.Monetary(string="Last Purchase Cost", readonly=True)
    last_vendor_id = fields.Many2one('res.partner', string="Last Vendor", readonly=True)
    average_cost = fields.Monetary(string="Average Purchase Cost", readonly=True, aggregator='avg')
    min_cost = fields.Monetary(string="Lowest Cost", readonly=True, aggregator='min')
    max_cost = fields.Monetary(string="Highest Cost", readonly=True, aggregator='max')
    qty_purchased = fields.Float(string="Qty Purchased", readonly=True, digits='Product Unit')
    order_count = fields.Integer(string="Purchases", readonly=True)

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute(f"""
            CREATE OR REPLACE VIEW {self._table} AS (
                WITH lines AS (
                    SELECT l.id,
                           l.product_id,
                           po.company_id,
                           po.partner_id,
                           COALESCE(po.date_approve, po.date_order) AS dt,
                           l.price_unit / COALESCE(NULLIF(po.currency_rate, 0), 1.0)
                               * product_uom.factor / NULLIF(line_uom.factor, 0) AS cost,
                           l.product_qty * line_uom.factor / NULLIF(product_uom.factor, 0) AS qty
                      FROM purchase_order_line l
                      JOIN purchase_order po ON po.id = l.order_id
                      JOIN product_product p ON p.id = l.product_id
                      JOIN product_template t ON t.id = p.product_tmpl_id
                      JOIN uom_uom line_uom ON line_uom.id = l.product_uom_id
                      JOIN uom_uom product_uom ON product_uom.id = t.uom_id
                     WHERE l.display_type IS NULL
                       AND po.state IN ('purchase', 'done')
                       AND l.product_qty > 0
                )
                SELECT min(lines.id) AS id,
                       lines.product_id,
                       p.default_code,
                       p.barcode,
                       t.categ_id,
                       t.isl_brand_group_id,
                       t.isl_brand_id,
                       lines.company_id,
                       min(lines.dt) AS first_date,
                       (array_agg(lines.cost ORDER BY lines.dt, lines.id))[1] AS first_cost,
                       max(lines.dt) AS last_date,
                       (array_agg(lines.cost ORDER BY lines.dt DESC, lines.id DESC))[1] AS last_cost,
                       (array_agg(lines.partner_id ORDER BY lines.dt DESC, lines.id DESC))[1] AS last_vendor_id,
                       sum(lines.cost * lines.qty) / NULLIF(sum(lines.qty), 0) AS average_cost,
                       min(lines.cost) AS min_cost,
                       max(lines.cost) AS max_cost,
                       sum(lines.qty) AS qty_purchased,
                       count(*) AS order_count
                  FROM lines
                  JOIN product_product p ON p.id = lines.product_id
                  JOIN product_template t ON t.id = p.product_tmpl_id
                 GROUP BY lines.product_id, p.default_code, p.barcode, t.categ_id,
                          t.isl_brand_group_id, t.isl_brand_id, lines.company_id
            )
        """)
