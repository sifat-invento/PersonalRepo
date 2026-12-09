from odoo import fields, models
from odoo.addons.isl_bib_report_engine.models.report_engine import comparison_dates
from odoo.tools import SQL

PRODUCT = ('product_id', 'product.product')
VENDOR = ('partner_id', 'res.partner')
CATEG = ('categ_id', 'product.category')
BRAND = ('isl_brand_id', 'isl.brand')
SIGN = "CASE WHEN am.move_type = 'in_refund' THEN -1 ELSE 1 END"


class IslPurchaseReportEngine(models.AbstractModel):
    """Purchase BRD reports in the aging-summary layout (engine in isl_bib_report_engine)."""
    _name = 'isl.purchase.report.engine'
    _inherit = ['isl.inv2.report.engine']
    _description = "Purchase Report Engine (SQL)"
    _isl_dated = True

    def _isl_ctx(self, options, scope=None):
        ctx = super()._isl_ctx(options, scope)
        if options.get('date'):
            ctx['sdate'] = fields.Date.from_string(options['date']['date_from'])
            ctx['edate'] = fields.Date.from_string(options['date']['date_to'])
        return ctx

    def _isl_products_sql(self, ctx, alias):
        if ctx['product_ids'] is None:
            return SQL("")
        return SQL("AND %s = ANY(%s)", SQL(alias), ctx['product_ids'])

    def _isl_enrich_partners(self, rows, key):
        partners = {p.id: p.display_name for p in self.env['res.partner'].browse({r[key] for r in rows if r[key]})}
        for row in rows:
            row['vendor'] = partners.get(row[key], '')
        return rows


class IslPurchaseProductDetailsHandler(models.AbstractModel):
    """BRD report #9 Product Purchase Details: posted vendor bill lines per product."""
    _name = 'isl.purchase.product.details.handler'
    _inherit = ['isl.purchase.report.engine']
    _description = "Product Purchase Details Handler (SQL)"
    _isl_levels = [PRODUCT]
    _isl_sum_labels = ['qty', 'total_value']
    _isl_has_documents = True

    def _isl_bill_where(self, ctx):
        return SQL(
            """FROM account_move_line aml
                 JOIN account_move am ON am.id = aml.move_id
                WHERE am.move_type IN ('in_invoice', 'in_refund') AND am.state = 'posted'
                  AND aml.display_type = 'product'
                  AND am.invoice_date BETWEEN %s AND %s %s""",
            ctx['sdate'], ctx['edate'], self._isl_products_sql(ctx, 'aml.product_id'))

    def _isl_grain_sql(self, ctx):
        return SQL(
            """SELECT aml.product_id, SUM(aml.quantity * %(sign)s) AS qty,
                      SUM(aml.price_subtotal * %(sign)s) AS total_value, COUNT(*) AS doc_count
                 %(bills)s
             GROUP BY aml.product_id""", sign=SQL(SIGN), bills=self._isl_bill_where(ctx))

    def _isl_documents_sql(self, ctx):
        return SQL(
            """SELECT aml.product_id, aml.id AS o_id, 0 AS o_side, am.invoice_date AS o_date,
                      am.name AS reference, am.partner_id, aml.quantity * %(sign)s AS qty,
                      aml.price_unit AS unit_cost, aml.price_subtotal * %(sign)s AS total_value,
                      NULL::int AS lot_key, NULL::int AS picking_id, NULL::int AS picking_type_id,
                      FALSE AS is_inventory
                 %(bills)s""", sign=SQL(SIGN), bills=self._isl_bill_where(ctx))

    def _isl_enrich_documents(self, rows):
        return self._isl_enrich_partners(super()._isl_enrich_documents(rows), 'partner_id')

    def _isl_document_values(self, ctx, row):
        return {'date': row['o_date'], 'reference': row['reference'], 'vendor': row['vendor'],
                'qty': row['qty'], 'unit_cost': row['unit_cost'], 'total_value': row['total_value']}


class IslPurchasePriceHistoryHandler(models.AbstractModel):
    """BRD report #10 SKU Purchase Price History: first, last and average purchase cost per product. Not dated."""
    _name = 'isl.purchase.price.history.handler'
    _inherit = ['isl.purchase.report.engine']
    _description = "SKU Purchase Price History Handler (SQL)"
    _isl_dated = False
    _isl_levels = [PRODUCT]
    _isl_sum_labels = ['qty_purchased']
    _isl_leaf_labels = ['first_cost', 'last_cost', 'average_cost']

    def _isl_grain_sql(self, ctx):
        return SQL(
            """SELECT h.product_id, h.qty_purchased, h.first_cost, h.last_cost, h.average_cost, 0 AS doc_count
                 FROM isl_purchase_price_history h
                WHERE TRUE %(products)s""",
            products=self._isl_products_sql(ctx, 'h.product_id'))


class IslPurchaseAnalysisHandler(models.AbstractModel):
    """BRD report #23 Purchase Analysis: confirmed purchase order lines by vendor, with the period."""
    _name = 'isl.purchase.analysis.handler'
    _inherit = ['isl.purchase.report.engine']
    _description = "Purchase Analysis Handler (SQL)"
    _isl_levels = [VENDOR]
    _isl_sum_labels = ['qty', 'total_value']
    _isl_has_documents = True

    def _isl_po_where(self, ctx):
        return SQL(
            """FROM purchase_order_line pol
                 JOIN purchase_order po ON po.id = pol.order_id
                WHERE po.state IN ('purchase', 'done') AND pol.display_type IS NULL
                  AND po.date_approve::date BETWEEN %s AND %s %s""",
            ctx['sdate'], ctx['edate'], self._isl_products_sql(ctx, 'pol.product_id'))

    def _isl_grain_sql(self, ctx):
        return SQL(
            """SELECT po.partner_id, SUM(pol.product_qty) AS qty, SUM(pol.price_subtotal) AS total_value,
                      COUNT(*) AS doc_count
                 %(po)s
             GROUP BY po.partner_id""", po=self._isl_po_where(ctx))

    def _isl_documents_sql(self, ctx):
        return SQL(
            """SELECT po.partner_id, pol.id AS o_id, 0 AS o_side, po.date_approve AS o_date,
                      po.name AS reference, po.state AS o_state, pol.product_id AS product_id, pol.product_qty AS qty,
                      pol.price_unit AS unit_cost, pol.price_subtotal AS total_value,
                      NULL::int AS lot_key, NULL::int AS picking_id, NULL::int AS picking_type_id,
                      FALSE AS is_inventory
                 %(po)s""", po=self._isl_po_where(ctx))

    def _isl_enrich_documents(self, rows):
        rows = self._isl_enrich_partners(super()._isl_enrich_documents(rows), 'partner_id')
        products = {p.id: p.display_name for p in self.env['product.product'].browse({r['product_id'] for r in rows})}
        for row in rows:
            row['product'] = products.get(row['product_id'], '')
        return rows

    def _isl_document_values(self, ctx, row):
        selection = self.env['purchase.order']._fields['state'].selection
        selection = dict(selection(self.env['purchase.order']) if callable(selection) else selection)
        return {'date': self._isl_local_date(row['o_date']), 'reference': row['reference'], 'vendor': row['vendor'],
                'product': row['product'], 'status': selection.get(row['o_state'], ''), 'qty': row['qty'],
                'unit_cost': row['unit_cost'], 'total_value': row['total_value']}


class IslPurchaseComparisonHandler(models.AbstractModel):
    """BRD report #10 Periodical Purchase Comparison: Product Category > Brand > Product > Vendor, current period
    against the same period last year (YoY) and the period before (MoM). Filters: product / SKU, category,
    brand and vendor."""
    _name = 'isl.purchase.comparison.handler'
    _inherit = ['isl.purchase.report.engine']
    _description = "Periodical Purchase Comparison Handler (SQL)"
    _isl_levels = [CATEG, BRAND, PRODUCT, VENDOR]
    _isl_filter_keys = ['isl_product_ids', 'isl_categ_ids', 'isl_brand_ids', 'isl_vendor_ids']
    _isl_sum_labels = ['qty', 'value', 'py_value', 'pm_value', 'yoy_pct', 'mom_pct']

    def _custom_options_initializer(self, report, options, previous_options):
        super()._custom_options_initializer(report, options, previous_options)
        for key in ('isl_brand_ids', 'isl_vendor_ids'):
            options[key] = previous_options.get(key) or []
        options['custom_display_config']['templates']['AccountReportFilters'] = \
            'isl_bib_purchase_report.PurchaseComparisonFilters'

    def _isl_ctx(self, options, scope=None):
        ctx = super()._isl_ctx(options, scope)
        ctx.update(comparison_dates(options))
        conditions = []
        if ctx['product_ids'] is not None:
            conditions.append(SQL("pol.product_id = ANY(%s)", ctx['product_ids']))
        if options.get('isl_brand_ids'):
            conditions.append(SQL("pt.isl_brand_id = ANY(%s)", options['isl_brand_ids']))
        if options.get('isl_vendor_ids'):
            conditions.append(SQL("po.partner_id = ANY(%s)", options['isl_vendor_ids']))
        ctx['filter_sql'] = SQL("AND %s", SQL(" AND ").join(conditions)) if conditions else SQL("")
        return ctx

    def _isl_finalize_values(self, values):
        """YoY % and MoM % from the summed values of the line, so every level shows them."""
        def pct(new, old):
            return 100.0 * (new - old) / old if old else 0.0
        values = dict(values)
        values['yoy_pct'] = pct(values['value'], values['py_value'])
        values['mom_pct'] = pct(values['value'], values['pm_value'])
        return values

    def _isl_grain_sql(self, ctx):
        def span(a, b):
            return SQL("po.date_approve::date BETWEEN %s AND %s", a, b)
        return SQL(
            """SELECT pt.categ_id, pt.isl_brand_id, pol.product_id, po.partner_id,
                      COALESCE(SUM(pol.product_qty) FILTER (WHERE %(cur)s), 0) AS qty,
                      COALESCE(SUM(pol.price_subtotal) FILTER (WHERE %(cur)s), 0) AS value,
                      COALESCE(SUM(pol.price_subtotal) FILTER (WHERE %(py)s), 0) AS py_value,
                      COALESCE(SUM(pol.price_subtotal) FILTER (WHERE %(pm)s), 0) AS pm_value,
                      0 AS yoy_pct, 0 AS mom_pct, 0 AS doc_count
                 FROM purchase_order_line pol
                 JOIN purchase_order po ON po.id = pol.order_id
                 JOIN product_product pp ON pp.id = pol.product_id
                 JOIN product_template pt ON pt.id = pp.product_tmpl_id
                WHERE po.state IN ('purchase', 'done') AND pol.display_type IS NULL
                  AND po.date_approve::date BETWEEN %(lo)s AND %(hi)s %(filters)s
             GROUP BY pt.categ_id, pt.isl_brand_id, pol.product_id, po.partner_id""",
            cur=span(ctx['sdate'], ctx['edate']), py=span(ctx['py_s'], ctx['py_e']),
            pm=span(ctx['pm_s'], ctx['pm_e']),
            lo=min(ctx['py_s'], ctx['pm_s']), hi=ctx['edate'], filters=ctx['filter_sql'])
