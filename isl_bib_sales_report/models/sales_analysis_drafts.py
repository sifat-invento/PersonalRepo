from odoo import models, tools


class IslSalesAnalysisIncludingDrafts(models.Model):
    """Same invoiced sales analysis as isl_bib_sales, but the BRD sales reports also count draft customer invoices
    (drafts that are not cancelled), so the reports show data before every invoice is posted."""
    _inherit = 'isl.sales.analysis'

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
                     WHERE am.state IN ('posted', 'draft')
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
