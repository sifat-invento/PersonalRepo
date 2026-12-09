from odoo import fields, models
from odoo.addons.isl_bib_report_engine.models.report_engine import comparison_dates
from odoo.tools import SQL

PARTNER = ('partner_id', 'res.partner')
CUSTOMER_GROUP = ('isl_customer_group_id', 'isl.customer.group')
PARTNER_GROUP = ('isl_partner_group_id', 'isl.partner.group')
PRODUCT = ('product_id', 'product.product')
DEPARTMENT = ('isl_customer_department_id', 'hr.department')
CATEGORY = ('categ_id', 'product.category')
PERIOD = ('isl_period', None)  # month of the invoice date, yyyy-mm: a plain value, no record model

SUMS = ['qty_sold', 'qty_returned', 'gross_sales', 'return_amount', 'customer_discount', 'invoice_discount',
        'price_change', 'net_sales']
# sales filters (options key -> column of isl_sales_analysis) shared by the sales reports
SALES_FILTERS = [
    ('isl_dept_ids', 'isl_customer_department_id'),
    ('isl_customer_group_ids', 'isl_customer_group_id'),
    ('isl_partner_group_ids', 'isl_partner_group_id'),
    ('isl_partner_ids', 'partner_id'),
    ('isl_brand_ids', 'isl_brand_id'),
]
MARGIN_SUMS = ['qty_sold', 'qty_returned', 'sales_amount', 'return_amount', 'sales_cost', 'return_cost', 'margin',
               'net_sales']


class IslSalesReportEngine(models.AbstractModel):
    """Sales BRD reports on the invoiced sales analysis (isl.sales.analysis), in the aging-summary layout."""
    _name = 'isl.sales.report.engine'
    _inherit = ['isl.inv2.report.engine']
    _description = "Sales Report Engine (SQL)"
    _isl_dated = True
    _isl_filter_keys = ['isl_product_ids', 'isl_categ_ids'] + [key for key, _column in SALES_FILTERS]

    def _custom_options_initializer(self, report, options, previous_options):
        super()._custom_options_initializer(report, options, previous_options)
        options['custom_display_config']['templates']['AccountReportFilters'] = \
            'isl_bib_sales_report.SalesReportFilters'

    def _isl_ctx(self, options, scope=None):
        ctx = super()._isl_ctx(options, scope)
        ctx['sdate'] = fields.Date.from_string(options['date']['date_from'])
        ctx['edate'] = fields.Date.from_string(options['date']['date_to'])
        ctx['filter_sql'] = self._isl_sales_filter_sql(options, ctx['product_ids'])
        return ctx

    def _isl_extra_columns(self, options, model, ids):
        if model == 'res.partner' and 'customer_id' in {col['expression_label'] for col in options['columns']}:
            return {partner.id: {'customer_id': partner.isl_customer_code or ''}
                    for partner in self.env['res.partner'].with_context(active_test=False).browse(ids)}
        if model == 'isl.partner.group' and 'partner_group_id' in {col['expression_label'] for col in options['columns']}:
            return {group.id: {'partner_group_id': group.code or ''}
                    for group in self.env['isl.partner.group'].with_context(active_test=False).browse(ids)}
        return super()._isl_extra_columns(options, model, ids)

    def _isl_level_names(self, model, values):
        if model is None:
            return {value: value for value in values}
        return super()._isl_level_names(model, values)

    def _isl_sales_filter_sql(self, options, product_ids, alias='s'):
        """Product, category, customer department/group, partner group, customer and brand filters."""
        conditions = []
        if product_ids is not None:
            conditions.append(SQL("%s.product_id = ANY(%s)", SQL(alias), product_ids))
        for key, column in SALES_FILTERS:
            if options.get(key):
                conditions.append(SQL("%s.%s = ANY(%s)", SQL(alias), SQL.identifier(column), options[key]))
        if not conditions:
            return SQL("")
        return SQL("AND %s", SQL(" AND ").join(conditions))

    def _isl_sales_where(self, ctx, alias='s'):
        return SQL("WHERE %s.date BETWEEN %s AND %s %s", SQL(alias), ctx['sdate'], ctx['edate'], ctx['filter_sql'])

    def _isl_enrich_documents(self, rows):
        rows = super()._isl_enrich_documents(rows)
        moves = {m.id: m.name for m in self.env['account.move'].browse({r['move_id'] for r in rows if r['move_id']})}
        orders = {o.id: o.name for o in self.env['sale.order'].browse({r['sale_order_id'] for r in rows if r['sale_order_id']})}
        partners = {p.id: p.display_name for p in self.env['res.partner'].browse({r['partner_id'] for r in rows if r['partner_id']})}
        for row in rows:
            row['reference'] = moves.get(row['move_id'], '')
            row['doc_type'] = self.env._("Invoice") if row['move_type'] == 'out_invoice' else self.env._("Credit Note")
            row['ref_number'] = orders.get(row['sale_order_id'], '')
            row['customer_name'] = partners.get(row['partner_id'], '')
        return rows


class IslSalesGrossToNetHandler(models.AbstractModel):
    """BRD report #5 Customer - Gross to Net Sales Summary: Customer Group > Customer, like the aging summary."""
    _name = 'isl.sales.gross.net.handler'
    _inherit = ['isl.sales.report.engine']
    _description = "Customer - Gross to Net Sales Handler (SQL)"
    _isl_levels = [CUSTOMER_GROUP, PARTNER]
    _isl_sum_labels = SUMS
    _isl_leaf_labels = ['ns_percent']

    def _isl_grain_sql(self, ctx):
        return SQL(
            """SELECT s.isl_customer_group_id, s.partner_id,
                      SUM(s.quantity) FILTER (WHERE s.move_type = 'out_invoice') AS qty_sold,
                      -SUM(s.quantity) FILTER (WHERE s.move_type = 'out_refund') AS qty_returned,
                      SUM(s.gross_sales) AS gross_sales, SUM(s.return_amount) AS return_amount,
                      SUM(s.customer_discount) AS customer_discount, SUM(s.invoice_discount) AS invoice_discount,
                      SUM(s.price_change) AS price_change, SUM(s.net_sales) AS net_sales,
                      CASE WHEN SUM(s.gross_sales) <> 0 THEN 100.0 * SUM(s.net_sales) / SUM(s.gross_sales)
                           ELSE 0 END AS ns_percent,
                      0 AS doc_count
                 FROM isl_sales_analysis s %(where)s
             GROUP BY s.isl_customer_group_id, s.partner_id""",
            where=self._isl_sales_where(ctx))


class IslSalesNetMarginPartnerGroupHandler(models.AbstractModel):
    """BRD report #6 Customer - Net Sales Margin Summary: by Partner Group."""
    _name = 'isl.sales.net.margin.handler'
    _inherit = ['isl.sales.report.engine']
    _description = "Customer - Net Sales Margin Handler (SQL)"
    _isl_levels = [PARTNER_GROUP]
    _isl_sum_labels = MARGIN_SUMS
    _isl_leaf_labels = ['margin_percent']

    def _isl_grain_sql(self, ctx):
        return SQL(
            """SELECT s.isl_partner_group_id,
                      SUM(s.quantity) FILTER (WHERE s.move_type = 'out_invoice') AS qty_sold,
                      -SUM(s.quantity) FILTER (WHERE s.move_type = 'out_refund') AS qty_returned,
                      SUM(s.sales_amount) AS sales_amount, SUM(s.return_amount) AS return_amount,
                      SUM(s.sales_cost) AS sales_cost, SUM(s.return_cost) AS return_cost,
                      SUM(s.margin) AS margin, SUM(s.net_sales) AS net_sales,
                      CASE WHEN SUM(s.net_sales) <> 0 THEN 100.0 * SUM(s.margin) / SUM(s.net_sales)
                           ELSE 0 END AS margin_percent,
                      0 AS doc_count
                 FROM isl_sales_analysis s %(where)s
             GROUP BY s.isl_partner_group_id""",
            where=self._isl_sales_where(ctx))


class IslSalesNetMarginProductHandler(models.AbstractModel):
    """BRD report #7 Product - Net Sales Margin Summary: by product."""
    _name = 'isl.sales.product.margin.handler'
    _inherit = ['isl.sales.report.engine']
    _description = "Product - Net Sales Margin Handler (SQL)"
    _isl_levels = [PRODUCT]
    _isl_sum_labels = MARGIN_SUMS
    _isl_leaf_labels = ['margin_percent']

    def _isl_grain_sql(self, ctx):
        return SQL(
            """SELECT s.product_id,
                      SUM(s.quantity) FILTER (WHERE s.move_type = 'out_invoice') AS qty_sold,
                      -SUM(s.quantity) FILTER (WHERE s.move_type = 'out_refund') AS qty_returned,
                      SUM(s.sales_amount) AS sales_amount, SUM(s.return_amount) AS return_amount,
                      SUM(s.sales_cost) AS sales_cost, SUM(s.return_cost) AS return_cost,
                      SUM(s.margin) AS margin, SUM(s.net_sales) AS net_sales,
                      CASE WHEN SUM(s.net_sales) <> 0 THEN 100.0 * SUM(s.margin) / SUM(s.net_sales)
                           ELSE 0 END AS margin_percent,
                      0 AS doc_count
                 FROM isl_sales_analysis s %(where)s
             GROUP BY s.product_id""",
            where=self._isl_sales_where(ctx))


class IslSalesProductDetailsHandler(models.AbstractModel):
    """BRD report #19 Product Sales Details: each invoice / credit note line of a product."""
    _name = 'isl.sales.product.details.handler'
    _inherit = ['isl.sales.report.engine']
    _description = "Product Sales Details Handler (SQL)"
    _isl_levels = [PRODUCT]
    _isl_sum_labels = ['qty', 'total_amount']
    _isl_has_documents = True

    def _isl_grain_sql(self, ctx):
        return SQL(
            """SELECT s.product_id, SUM(s.quantity) AS qty, SUM(s.total_amount) AS total_amount,
                      COUNT(*) AS doc_count
                 FROM isl_sales_analysis s %(where)s
             GROUP BY s.product_id""",
            where=self._isl_sales_where(ctx))

    def _isl_documents_sql(self, ctx):
        return SQL(
            """SELECT s.product_id, s.id AS o_id, 0 AS o_side, s.date AS o_date, s.move_id, s.sale_order_id,
                      s.partner_id, s.customer_code, s.city, s.move_type, s.quantity AS qty, s.price_unit,
                      s.total_amount, NULL::int AS lot_key, NULL::int AS picking_id,
                      NULL::int AS picking_type_id, FALSE AS is_inventory
                 FROM isl_sales_analysis s %(where)s""",
            where=self._isl_sales_where(ctx))

    def _isl_document_values(self, ctx, row):
        return {'date': row['o_date'], 'reference': row['reference'],
                'ref_number': row['ref_number'], 'customer_id': row['customer_code'] or '',
                'customer_name': row['customer_name'], 'customer_location': row['city'] or '',
                'qty': row['qty'], 'price_unit': row['price_unit'], 'total_amount': row['total_amount']}


class IslSalesAnalysisReportHandler(models.AbstractModel):
    """BRD report #30 Sales Analysis: Customer Department > Customer Group > Partner Group > Customer >
    Product Category > Product, sales quantity and value. The date range is the Sales by Date filter."""
    _name = 'isl.sales.analysis.report.handler'
    _inherit = ['isl.sales.report.engine']
    _description = "Sales Analysis Handler (SQL)"
    _isl_levels = [PERIOD, DEPARTMENT, CUSTOMER_GROUP, PARTNER_GROUP, PARTNER, CATEGORY, PRODUCT]
    _isl_sum_labels = ['qty_sold', 'qty_returned', 'net_sales']

    def _isl_grain_sql(self, ctx):
        return SQL(
            """SELECT to_char(s.date, 'YYYY-MM') AS isl_period, s.isl_customer_department_id,
                      s.isl_customer_group_id, s.isl_partner_group_id,
                      s.partner_id, s.categ_id, s.product_id,
                      SUM(s.quantity) FILTER (WHERE s.move_type = 'out_invoice') AS qty_sold,
                      -SUM(s.quantity) FILTER (WHERE s.move_type = 'out_refund') AS qty_returned,
                      SUM(s.net_sales) AS net_sales, 0 AS doc_count
                 FROM isl_sales_analysis s %(where)s
             GROUP BY to_char(s.date, 'YYYY-MM'), s.isl_customer_department_id,
                      s.isl_customer_group_id, s.isl_partner_group_id,
                      s.partner_id, s.categ_id, s.product_id""",
            where=self._isl_sales_where(ctx))


class IslSalesComparisonHandler(models.AbstractModel):
    """BRD report #18 Periodical Sales Comparison: Customer Department > Customer Group > Customer, current
    period against the same period last year (YoY) and the period before (MoM)."""
    _name = 'isl.sales.comparison.handler'
    _inherit = ['isl.sales.report.engine']
    _description = "Periodical Sales Comparison Handler (SQL)"
    _isl_levels = [DEPARTMENT, CUSTOMER_GROUP, PARTNER]
    _isl_sum_labels = ['qty', 'value', 'py_qty', 'py_value', 'pm_value', 'yoy_pct', 'mom_pct']

    def _custom_options_initializer(self, report, options, previous_options):
        super()._custom_options_initializer(report, options, previous_options)
        options['isl_measure'] = previous_options.get('isl_measure') or 'both'

    def _isl_ctx(self, options, scope=None):
        ctx = super()._isl_ctx(options, scope)
        ctx.update(comparison_dates(options))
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
        span = lambda a, b: SQL("s.date BETWEEN %s AND %s", a, b)  # noqa: E731
        return SQL(
            """SELECT s.isl_customer_department_id, s.isl_customer_group_id, s.partner_id,
                      COALESCE(SUM(s.quantity) FILTER (WHERE %(cur)s), 0) AS qty,
                      COALESCE(SUM(s.net_sales) FILTER (WHERE %(cur)s), 0) AS value,
                      COALESCE(SUM(s.quantity) FILTER (WHERE %(py)s), 0) AS py_qty,
                      COALESCE(SUM(s.net_sales) FILTER (WHERE %(py)s), 0) AS py_value,
                      COALESCE(SUM(s.net_sales) FILTER (WHERE %(pm)s), 0) AS pm_value,
                      0 AS yoy_pct, 0 AS mom_pct, 0 AS doc_count
                 FROM isl_sales_analysis s
                WHERE s.date BETWEEN %(lo)s AND %(hi)s %(filters)s
             GROUP BY s.isl_customer_department_id, s.isl_customer_group_id, s.partner_id""",
            cur=span(ctx['sdate'], ctx['edate']), py=span(ctx['py_s'], ctx['py_e']),
            pm=span(ctx['pm_s'], ctx['pm_e']),
            lo=min(ctx['py_s'], ctx['pm_s']), hi=ctx['edate'], filters=ctx['filter_sql'])
