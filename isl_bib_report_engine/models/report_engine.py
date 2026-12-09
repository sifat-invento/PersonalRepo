import json
from datetime import datetime, time, timedelta

import pytz

from odoo import fields, models
from odoo.http import request
from dateutil.relativedelta import relativedelta

from odoo.tools import SQL, format_date

EPSILON = 1e-6


def comparison_dates(options):
    """Current period, same period last year (YoY) and the period before of the same length (MoM), as dates.
    Whole months are compared with whole months; any other range with the days right before it."""
    start = fields.Date.from_string(options['date']['date_from'])
    end = fields.Date.from_string(options['date']['date_to'])
    is_month_end = (end + timedelta(days=1)).day == 1
    if start.day == 1 and is_month_end:
        months = (end.year - start.year) * 12 + end.month - start.month + 1
        pm_s, pm_e = start - relativedelta(months=months), start - timedelta(days=1)
    else:
        pm_e = start - timedelta(days=1)
        pm_s = pm_e - (end - start)
    return {
        'sdate': start, 'edate': end,
        'py_s': start - relativedelta(years=1), 'py_e': end - relativedelta(years=1),
        'pm_s': pm_s, 'pm_e': pm_e,
    }
AGE_BUCKETS = [(30, 'age_30'), (60, 'age_60'), (90, 'age_90'), (180, 'age_180'), (365, 'age_365')]


class IslInvReportEngine(models.AbstractModel):
    """Engine of the Inventory BRD 5.14 reports, shown with the accounting report UI.

    A report declares its tree levels (e.g. Warehouse > Location > Product) and two SQL queries:

    * the *grain* query: one row per last-level key (warehouse, [location,] product) with the figures
      of the report, already filtered (no empty rows). Upper levels are sums of it, done by PostgreSQL.
    * the *documents* query (optional): the stock movements shown under a last-level line.

    Both queries receive a scope (the keys of the line being unfolded) that is applied at the source,
    so unfolding one warehouse only reads that warehouse's stock moves.
    """
    _name = 'isl.inv2.report.engine'
    _inherit = ['account.report.custom.handler']
    _description = "Inventory Report Engine (SQL)"

    _isl_dated = True             # reports on a period show the date filter; the others show current stock
    _isl_levels = []              # [(grain column, model)], the last one being the most detailed group
    _isl_sum_labels = []          # columns summed into every level and the total line
    _isl_leaf_labels = []         # columns shown on the last level only
    _isl_has_documents = False    # last-level lines unfold into stock movements
    _isl_location_scope = False   # the grain can be limited to one location at the source
    _isl_filter_keys = ('isl_warehouse_ids', 'isl_product_ids', 'isl_categ_ids')  # options the report filters on

    # ------------------------------------------------------------------
    # Options / display
    # ------------------------------------------------------------------
    def _custom_options_initializer(self, report, options, previous_options):
        super()._custom_options_initializer(report, options, previous_options)
        for key in self._isl_filter_keys:
            options[key] = previous_options.get(key) or []
        # stock figures only: no "draft journal entries" warning (warehouse users cannot read journal entries)
        options.pop('all_entries', None)
        options['custom_display_config'] = {
            'templates': {
                'AccountReportFilters': 'isl_bib_inventory_report_v2.StockReportFilters'
                if self._isl_dated else 'isl_bib_inventory_report_v2.StockReportFiltersCurrent',
            },
        }
        if self._isl_dated and options.get('date') and 'date' not in previous_options:
            # opened without a chosen period: show the last 12 months, so the report has data right away
            end = fields.Date.context_today(self)
            period = report._get_dates_period(end - relativedelta(months=12), end, 'range')
            period['filter'] = 'custom'
            options['date'] = period
            options['column_headers'] = [[dict(h, forced_options={'date': period}) for h in options['column_headers'][0]]] \
                if options.get('column_headers') else options.get('column_headers')
        if self._isl_dated and options.get('date'):
            # same header as Inventory Aging Summary: "As of <end date>" (the period start stays in the date filter)
            label = self.env._("As of %s", format_date(self.env, fields.Date.from_string(options['date']['date_to'])))
            for headers in options.get('column_headers', []):
                for header in headers:
                    if header.get('forced_options', {}).get('date', {}).get('mode') == options['date']['mode']:
                        header['name'] = label

    def _caret_options_initializer(self):
        return {
            'product.product': [{'name': self.env._("View Product"), 'action': 'caret_option_open_record_form'}],
            'stock.picking': [{'name': self.env._("View Transfer"), 'action': 'caret_option_open_record_form'}],
        }

    def _dynamic_lines_generator(self, report, options, all_column_groups_expression_totals, warnings=None):
        return [(0, line) for line in self._isl_render(report, options)]

    def _custom_unfold_all_batch_data_generator(self, report, options, lines_to_expand_by_function):
        """Unfold all / print / export: the whole dataset in two queries, shared by every line expansion."""
        if not lines_to_expand_by_function.get('_report_expand_unfoldable_line_isl_tree'):
            return None
        return {'isl_full_data': self._isl_full_data(options)}

    def _report_expand_unfoldable_line_isl_tree(self, line_dict_id, groupby, options, progress, offset,
                                                unfold_all_batch_data=None):
        report = self.env['account.report'].browse(options['report_id'])
        full = (unfold_all_batch_data or {}).get('isl_full_data')
        return {'lines': self._isl_render(report, options, line_dict_id, full)}

    # ------------------------------------------------------------------
    # Scope: what the queries read
    # ------------------------------------------------------------------
    def _isl_tz(self):
        tz = self.env.context.get('tz') or self.env.user.tz or 'UTC'
        return tz if tz in pytz.all_timezones_set else 'UTC'

    def _isl_period(self, options):
        tz = pytz.timezone(self._isl_tz())

        def to_utc(day, end):
            local = tz.localize(datetime.combine(fields.Date.from_string(day), time.max if end else time.min))
            return local.astimezone(pytz.utc).replace(tzinfo=None)

        return to_utc(options['date']['date_from'], False), to_utc(options['date']['date_to'], True)

    def _isl_product_ids(self, options):
        """Selected product ids, or None for all products."""
        product_ids = set(options.get('isl_product_ids') or [])
        if options.get('isl_categ_ids'):
            product_ids |= set(self.env['product.product'].with_context(active_test=False).search(
                [('categ_id', 'child_of', options['isl_categ_ids'])]).ids)
            return sorted(product_ids)
        return sorted(product_ids) or None

    def _isl_ctx(self, options, scope=None):
        """Parameters of the report queries, narrowed to the line being unfolded (scope)."""
        scope = scope or {}
        domain = [('company_id', 'in', self.env.companies.ids)]
        if options.get('isl_warehouse_ids'):
            domain.append(('id', 'in', options['isl_warehouse_ids']))
        if scope.get('warehouse_id'):
            domain.append(('id', '=', scope['warehouse_id']))
        warehouse_ids = self.env['stock.warehouse'].search(domain).ids

        # internal and transit locations of the warehouses, archived ones included (their history counts)
        self.env['stock.location'].flush_model(['warehouse_id', 'usage', 'isl_stock_use'])
        self.env.cr.execute(SQL(
            """SELECT id FROM stock_location
                WHERE warehouse_id = ANY(%s) AND usage IN ('internal', 'transit') %s""",
            warehouse_ids,
            SQL("AND id = %s", scope['location_id'])
            if self._isl_location_scope and scope.get('location_id') else SQL(""),
        ))
        location_ids = [row[0] for row in self.env.cr.fetchall()]

        product_ids = self._isl_product_ids(options)
        if scope.get('product_id'):
            product_ids = [scope['product_id']] if product_ids is None or scope['product_id'] in product_ids else []

        ctx = {
            'location_ids': location_ids,
            'product_ids': product_ids,
            'today': fields.Date.context_today(self),
            'tz': self._isl_tz(),
            'start': None,
            'end': None,
        }
        if self._isl_dated:
            ctx['start'], ctx['end'] = self._isl_period(options)
        return ctx

    # ------------------------------------------------------------------
    # Shared SQL
    # ------------------------------------------------------------------
    def _isl_loc_cte(self, ctx):
        """CTE `loc`: the locations in scope with their warehouse and stock use (transit counts as staging)."""
        for model in ('stock.move.line', 'stock.move', 'stock.quant', 'product.product'):
            self.env[model].flush_model()
        return SQL(
            """loc AS (
                   SELECT l.id, l.warehouse_id, l.usage,
                          CASE WHEN l.usage = 'transit' THEN 'staging' ELSE COALESCE(l.isl_stock_use, 'usable') END AS stock_use
                     FROM stock_location l
                    WHERE l.id = ANY(%s)
               )""", ctx['location_ids'])

    def _isl_flows_cte(self, ctx, until=None):
        """CTEs `loc` and `flows`: one row per done move line and side that touches a location in scope.

        side 0 = stock entering location_id (qty > 0), side 1 = stock leaving it (qty < 0);
        other_wh is the warehouse on the other side, NULL when it is out of scope.
        A move between two locations in scope gives two rows.
        """
        return SQL(
            """%(loc)s,
               ml AS (
                   SELECT ml.id, ml.move_id, ml.date, ml.product_id, COALESCE(ml.lot_id, 0) AS lot_key,
                          ml.location_id, ml.location_dest_id, ml.quantity_product_uom::float8 AS qty
                     FROM stock_move_line ml
                    WHERE ml.state = 'done'
                      AND (ml.location_id = ANY(%(locations)s) OR ml.location_dest_id = ANY(%(locations)s))
                      %(until)s %(products)s
               ),
               flows AS (
                   SELECT ml.id AS ml_id, 0 AS side, ml.move_id, ml.date, ml.product_id, ml.lot_key,
                          d.id AS location_id, d.warehouse_id, s.warehouse_id AS other_wh, ml.qty
                     FROM ml
                     JOIN loc d ON d.id = ml.location_dest_id
                LEFT JOIN loc s ON s.id = ml.location_id
                UNION ALL
                   SELECT ml.id, 1, ml.move_id, ml.date, ml.product_id, ml.lot_key,
                          s.id, s.warehouse_id, d.warehouse_id, -ml.qty
                     FROM ml
                     JOIN loc s ON s.id = ml.location_id
                LEFT JOIN loc d ON d.id = ml.location_dest_id
               )""",
            loc=self._isl_loc_cte(ctx),
            locations=ctx['location_ids'],
            until=SQL("AND ml.date <= %s", until) if until else SQL(""),
            products=SQL("AND ml.product_id = ANY(%s)", ctx['product_ids']) if ctx['product_ids'] is not None
            else SQL(""),
        )

    def _isl_local_date_sql(self, ctx, column):
        return SQL("((%s AT TIME ZONE 'UTC') AT TIME ZONE %s)::date", column, ctx['tz'])

    def _isl_cost_sql(self, alias):
        """Unit cost of the product of the current company (company-dependent field, read in SQL)."""
        return SQL("COALESCE(%s, 0)::float8", self.env['product.product']._field_to_sql(alias, 'standard_price'))

    def _isl_receipts_cte(self):
        """CTEs `wh_flows` and `receipts` (needs `flows`): receipts into a warehouse with the quantity issued
        from them, first in first out, per warehouse / product / lot. Moves inside a warehouse are skipped.

        A receipt keeps min(qty, max(received so far - issued in total, 0)).
        """
        return SQL(
            """wh_flows AS (
                   SELECT * FROM flows WHERE other_wh IS DISTINCT FROM warehouse_id
               ),
               receipts AS (
                   SELECT r.*, LEAST(r.qty, GREATEST(r.cum_in - r.issued, 0)) AS balance
                     FROM (SELECT f.*,
                                  SUM(CASE WHEN f.side = 0 THEN f.qty ELSE 0 END) OVER (
                                      PARTITION BY f.warehouse_id, f.product_id, f.lot_key
                                      ORDER BY f.date, f.ml_id, f.side ROWS UNBOUNDED PRECEDING) AS cum_in,
                                  -SUM(CASE WHEN f.side = 1 THEN f.qty ELSE 0 END) OVER (
                                      PARTITION BY f.warehouse_id, f.product_id, f.lot_key) AS issued
                             FROM wh_flows f) r
                    WHERE r.side = 0
               )""")

    def _isl_document_columns_sql(self, alias):
        """Columns of the stock move used to name and describe a document line."""
        return SQL("%(m)s.reference, %(m)s.picking_id, %(m)s.picking_type_id, %(m)s.is_inventory",
                   m=SQL.identifier(alias))

    # ------------------------------------------------------------------
    # Report-specific SQL
    # ------------------------------------------------------------------
    def _isl_grain_sql(self, ctx):
        """SELECT <level columns>, <sum and leaf labels>, doc_count — one row per last-level key."""
        raise NotImplementedError

    def _isl_documents_sql(self, ctx):
        """SELECT <level columns>, o_date, o_id, o_side, <document fields> — the documents of the last level."""
        raise NotImplementedError

    def _isl_document_values(self, ctx, row):
        """Column values of a document line."""
        raise NotImplementedError

    # ------------------------------------------------------------------
    # Data access
    # ------------------------------------------------------------------
    def _isl_labels(self):
        return [*self._isl_sum_labels, *self._isl_leaf_labels, 'doc_count']

    @staticmethod
    def _isl_where(alias, scope):
        if not scope:
            return SQL("")
        return SQL("WHERE %s", SQL(" AND ").join(
            SQL("%s = %s", SQL.identifier(alias, key), value) for key, value in scope.items()))

    def _isl_group_rows(self, ctx, depth, scope):
        """Rows of one tree level (depth) under the scope, summed by PostgreSQL from the grain query."""
        keys = SQL(", ").join(SQL.identifier('g', key) for key, _model in self._isl_levels[:depth + 1])
        self.env.cr.execute(SQL(
            "SELECT %(keys)s, %(sums)s FROM (%(grain)s) g %(where)s GROUP BY %(keys)s",
            keys=keys,
            sums=SQL(", ").join(
                SQL("COALESCE(SUM(%s), 0)::float8 AS %s", SQL.identifier('g', label), SQL.identifier(label))
                for label in self._isl_labels()),
            grain=self._isl_grain_sql(ctx),
            where=self._isl_where('g', scope),
        ))
        return self.env.cr.dictfetchall()

    def _isl_document_rows(self, ctx, scope):
        self.env.cr.execute(SQL(
            "SELECT * FROM (%s) d %s ORDER BY d.o_date, d.o_id, d.o_side",
            self._isl_documents_sql(ctx), self._isl_where('d', scope)))
        return self._isl_enrich_documents(self.env.cr.dictfetchall())

    def _isl_enrich_documents(self, rows):
        """Document type, lot name and expiry date, read once for all the rows."""
        type_ids = {row['picking_type_id'] for row in rows if row.get('picking_type_id')}
        type_names = {t.id: t.name for t in self.env['stock.picking.type'].browse(type_ids)}
        lots = self.env['stock.lot'].browse({row['lot_key'] for row in rows if row.get('lot_key')})
        has_expiry = 'expiration_date' in self.env['stock.lot']._fields
        lot_info = {lot.id: (lot.name, self._isl_local_date(lot.expiration_date) if has_expiry else None)
                    for lot in lots}
        for row in rows:
            row['doc_type'] = type_names.get(row.get('picking_type_id')) or (
                self.env._("Inventory Adjustment") if row.get('is_inventory') else self.env._("Other"))
            row['lot'], row['expiry'] = lot_info.get(row.get('lot_key'), (None, None))
        return rows

    def _isl_local_date(self, value):
        return fields.Datetime.context_timestamp(self, value).date() if value else None

    def _isl_memo(self, key_parts, compute):
        """Result kept for the current HTTP request: print / export build the report more than once."""
        store = None
        if request:
            store = getattr(request, '_isl_inv2_memo', None)
            if store is None:
                store = request._isl_inv2_memo = {}
        if store is None:
            return compute()
        key = json.dumps(key_parts, sort_keys=True, default=str)
        if key not in store:
            store[key] = compute()
        return store[key]

    def _isl_options_key(self, options):
        return [self._name, self.env.uid, self.env.companies.ids,
                {k: options.get(k) for k in ('report_id', 'date', *self._isl_filter_keys)}]

    def _isl_full_data(self, options):
        """The whole report as a tree, from one grain query and one documents query."""
        def compute():
            ctx = self._isl_ctx(options)
            depth = len(self._isl_levels) - 1
            tree = {}
            for row in self._isl_group_rows(ctx, depth, {}):
                node = {'children': tree}
                for key, _model in self._isl_levels:
                    node = node['children'].setdefault(
                        row[key], {'values': dict.fromkeys(self._isl_labels(), 0.0), 'children': {}})
                    for label in self._isl_labels():
                        node['values'][label] += row[label]
            documents = {}
            if self._isl_has_documents:
                for row in self._isl_document_rows(ctx, {}):
                    documents.setdefault(tuple(row[key] for key, _model in self._isl_levels), []).append(
                        (row, self._isl_document_values(ctx, row)))
            return {'tree': tree, 'documents': documents}

        return self._isl_memo(['full', *self._isl_options_key(options)], compute)

    def _isl_children(self, options, depth, scope, full):
        """{key value: summed values} of the lines at depth under the scope."""
        if full is not None:
            nodes = full['tree']
            for key, _model in self._isl_levels[:depth]:
                nodes = nodes.get(scope[key], {}).get('children', {})
            return {value: node['values'] for value, node in nodes.items()}
        key = self._isl_levels[depth][0]
        ctx = self._isl_ctx(options, scope)
        return {row[key]: row for row in self._isl_group_rows(ctx, depth, scope)}

    def _isl_documents(self, options, scope, full):
        if full is not None:
            return full['documents'].get(tuple(scope[key] for key, _model in self._isl_levels), [])
        ctx = self._isl_ctx(options, scope)
        return [(row, self._isl_document_values(ctx, row)) for row in self._isl_document_rows(ctx, scope)]

    # ------------------------------------------------------------------
    # Line building
    # ------------------------------------------------------------------
    def _isl_line(self, report, options, line_id, name, level, values, parent_id=None, unfoldable=False, caret=None):
        digits = self.env['decimal.precision'].precision_get('Product Unit')
        currency = self.env.company.currency_id
        columns = []
        for column in options['columns']:
            value = values.get(column['expression_label'])
            if value is None:
                # keep the column identity: the header row takes its labels from the first line's cells
                columns.append(report._build_column_dict('', dict(column, figure_type='string'), options=options))
            else:
                columns.append(report._build_column_dict(
                    value, column, options=options, digits=digits,
                    currency=currency if column['figure_type'] == 'monetary' else False))
        line = {
            'id': line_id,
            'name': name,
            'level': level,
            'columns': columns,
            'unfoldable': unfoldable,
            'unfolded': unfoldable and bool(options.get('unfold_all') or line_id in options.get('unfolded_lines', [])),
        }
        if unfoldable:
            line['expand_function'] = '_report_expand_unfoldable_line_isl_tree'
        if parent_id:
            line['parent_id'] = parent_id
        if caret:
            line['caret_options'] = caret
        return line

    def _isl_extra_columns(self, options, model, ids):
        """Hook: text columns of the last level's records, {id: {expression label: text}}."""
        if model == 'product.product':
            return self._isl_product_columns(options, ids)
        return {}

    def _isl_level_names(self, model, values):
        """Hook: display names of the level values; a level without a record model names its values itself."""
        return {record.id: record.display_name
                for record in self.env[model].with_context(active_test=False).browse(values)}

    def _isl_finalize_values(self, values):
        """Hook: derived columns (percentages) computed from the summed columns of a line, for every level."""
        return values

    def _isl_render(self, report, options, parent_line_id=None, full=None):
        """Report lines of one level: the first level and the total line, or the direct children of
        parent_line_id (account_reports expands unfolded children in turn)."""
        if full is None and options.get('unfold_all'):
            full = self._isl_full_data(options)
        scope, depth = {}, 0
        if parent_line_id:
            # the line id holds the value of each level: ~account.report~<id>|~<model>~<value>|...
            parsed = report._parse_line_id(parent_line_id)[1:]
            for (key, _model), (_markup, _line_model, value) in zip(self._isl_levels, parsed):
                scope[key] = value
            depth = len(parsed)

        if depth >= len(self._isl_levels):  # under a last-level line: its documents
            if not self._isl_has_documents:
                return []
            return [self._isl_document_line(report, options, row, values, parent_line_id, depth + 1)
                    for row, values in self._isl_documents(options, scope, full)]

        _key, model = self._isl_levels[depth]
        last_level = depth == len(self._isl_levels) - 1
        children = self._isl_children(options, depth, scope, full)
        names = self._isl_level_names(model, [v for v in children if v])
        extra_info = self._isl_extra_columns(options, model, [v for v in children if v]) if last_level else {}

        lines, totals = [], dict.fromkeys(self._isl_sum_labels, 0.0)
        for value in sorted(children, key=lambda v: (names.get(v) or '').lower()):
            child = children[value]
            values = self._isl_finalize_values({label: child[label] for label in self._isl_sum_labels})
            if last_level:
                values.update({label: child[label] for label in self._isl_leaf_labels})
                values.update(extra_info.get(value, {}))
            lines.append(self._isl_line(
                report, options, report._get_generic_line_id(model, value, parent_line_id=parent_line_id),
                names.get(value) or self.env._("Undefined"), depth + 1, values, parent_id=parent_line_id,
                unfoldable=not last_level or (self._isl_has_documents and child['doc_count'] > 0),
                caret=model if model == 'product.product' else None))
            for label in self._isl_sum_labels:
                totals[label] += child[label]
        if not parent_line_id and lines:
            lines.append(self._isl_line(report, options, report._get_generic_line_id(None, None, markup='total'),
                                        self.env._("Total"), 1, self._isl_finalize_values(totals)))
        return lines

    def _isl_product_columns(self, options, product_ids):
        """Text columns of a product line (UoM, Barcode, Type), read only when the report has them."""
        labels = {column['expression_label'] for column in options['columns']}
        if not labels & {'uom', 'barcode', 'type', 'sku', 'product_name'}:
            return {}
        result = {}
        field = self.env['product.product']._fields['type']
        selection = field.selection(self.env['product.product']) if callable(field.selection) else field.selection
        types = dict(selection)
        for product in self.env['product.product'].with_context(active_test=False).browse(product_ids):
            info = result[product.id] = {}
            if 'uom' in labels:
                info['uom'] = product.uom_id.name
            if 'barcode' in labels:
                info['barcode'] = product.barcode or ''
            if 'type' in labels:
                info['type'] = types.get(product.type, '')
            if 'sku' in labels:
                info['sku'] = product.default_code or ''
            if 'product_name' in labels:
                info['product_name'] = product.name or ''
        return result

    def _isl_document_line(self, report, options, row, values, parent_id, level):
        """Leaf line for one stock movement; opens its transfer."""
        picking = row.get('picking_id')
        line_id = report._get_generic_line_id(
            'stock.picking' if picking else None, picking or None,
            markup=f"doc_{row['o_id']}_{row['o_side']}", parent_line_id=parent_id)
        return self._isl_line(report, options, line_id, row.get('reference') or row['doc_type'], level, values,
                              parent_id=parent_id, caret='stock.picking' if picking else None)

    @staticmethod
    def _isl_age_filters_sql(age):
        """SUM(qty) per age bucket, age being a number of days."""
        sums, lower = [], None
        for limit, label in AGE_BUCKETS:
            cond = SQL("%s <= %s", age, limit) if lower is None else SQL("%s > %s AND %s <= %s", age, lower, age, limit)
            sums.append((label, cond))
            lower = limit
        sums.append(('age_over', SQL("%s > %s", age, lower)))
        return sums
