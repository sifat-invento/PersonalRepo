from collections import defaultdict
from datetime import datetime, time

import pytz

from odoo import fields, models
from odoo.tools import SQL

EPSILON = 1e-6
AGE_BUCKETS = [(30, 'age_30'), (60, 'age_60'), (90, 'age_90'), (180, 'age_180'), (365, 'age_365')]


class IslStockReportHandler(models.AbstractModel):
    """Shared engine of the Inventory BRD 5.14 reports, shown with the accounting report UI."""
    _name = 'isl.stock.report.handler'
    _inherit = ['account.report.custom.handler']
    _description = "Inventory Report Custom Handler"

    _isl_dated = True  # reports on a period show the date filter; the others show current stock

    # ------------------------------------------------------------------
    # Options / display
    # ------------------------------------------------------------------
    def _custom_options_initializer(self, report, options, previous_options):
        super()._custom_options_initializer(report, options, previous_options)
        for key in ('isl_warehouse_ids', 'isl_product_ids', 'isl_categ_ids'):
            options[key] = previous_options.get(key) or []
        # stock figures only: no "draft journal entries" warning (warehouse users cannot read journal entries)
        options.pop('all_entries', None)
        options['custom_display_config'] = {
            'templates': {
                'AccountReportFilters': 'isl_bib_inventory_report.StockReportFilters'
                if self._isl_dated else 'isl_bib_inventory_report.StockReportFiltersCurrent',
            },
        }

    def _caret_options_initializer(self):
        return {
            'product.product': [{'name': self.env._("View Product"), 'action': 'caret_option_open_record_form'}],
            'stock.picking': [{'name': self.env._("View Transfer"), 'action': 'caret_option_open_record_form'}],
        }

    def _dynamic_lines_generator(self, report, options, all_column_groups_expression_totals, warnings=None):
        return [(0, line) for line in self._isl_report_lines(report, options)]

    def _isl_report_lines(self, report, options):
        raise NotImplementedError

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
        if parent_id:
            line['parent_id'] = parent_id
        if caret:
            line['caret_options'] = caret
        return line

    def _isl_total_line(self, report, options, values):
        return self._isl_line(report, options, report._get_generic_line_id(None, None, markup='total'),
                              self.env._("Total"), 1, values)

    @staticmethod
    def _isl_add(target, values, labels):
        for label in labels:
            if values.get(label) is not None:
                target[label] = target.get(label, 0.0) + values[label]

    def _isl_tree_lines(self, report, options, rows, levels, sum_labels, leaf_values=None):
        """Foldable tree: group levels (e.g. Warehouse > Location > Product), then optional document lines.

        :param rows: one dict per last-level key with the grouping ids, the line values and, optionally,
                     '_moves' (the documents shown under the last level, rendered with leaf_values)
        :param levels: [(row key, model)], the last one being the most detailed group
        :param sum_labels: column labels summed into upper groups and the total line
        """
        tree = {}
        for row in rows:
            node = {'children': tree}
            for key, _model in levels:
                node = node['children'].setdefault(row[key], {'values': {}, 'children': {}, 'moves': []})
                self._isl_add(node['values'], row, sum_labels)
            node['values'].update({k: v for k, v in row.items() if k not in sum_labels and not k.startswith('_')})
            node['moves'] += row.get('_moves', [])

        names = []
        for key, model in levels:
            records = self.env[model].browse({row[key] for row in rows if row[key]})
            names.append({record.id: record.display_name for record in records})

        lines, totals = [], dict.fromkeys(sum_labels, 0.0)

        def walk(nodes, depth, parent_id):
            key, model = levels[depth]
            last_level = depth == len(levels) - 1
            for value in sorted(nodes, key=lambda v: (names[depth].get(v) or '').lower()):
                node = nodes[value]
                line_id = report._get_generic_line_id(model, value, parent_line_id=parent_id)
                values = {label: node['values'].get(label, 0.0) for label in sum_labels}
                if last_level:
                    values = {**node['values'], **values}
                lines.append(self._isl_line(
                    report, options, line_id, names[depth].get(value) or self.env._("Undefined"), depth + 1, values,
                    parent_id=parent_id, unfoldable=not last_level or bool(node['moves']),
                    caret=model if model == 'product.product' else None))
                if depth == 0:
                    self._isl_add(totals, node['values'], sum_labels)
                if not last_level:
                    walk(node['children'], depth + 1, line_id)
                else:
                    for index, move in enumerate(node['moves']):
                        lines.append(self._isl_document_line(
                            report, options, move, line_id, depth + 2, index, leaf_values(move)))

        walk(tree, 0, None)
        if lines:
            lines.append(self._isl_total_line(report, options, totals))
        return lines

    def _isl_document_line(self, report, options, row, parent_id, level, index, values):
        """Leaf line for one stock movement; opens its transfer."""
        picking = row.get('picking_id')
        line_id = report._get_generic_line_id(
            'stock.picking' if picking else None, picking or None, markup=f'move_{index}', parent_line_id=parent_id)
        name = row['reference'] or row['doc_type']
        return self._isl_line(report, options, line_id, name, level, values, parent_id=parent_id,
                              caret='stock.picking' if picking else None)

    # ------------------------------------------------------------------
    # Data
    # ------------------------------------------------------------------
    def _isl_period(self, options):
        tz = pytz.timezone(self.env.user.tz or 'UTC')

        def to_utc(day, end):
            local = tz.localize(datetime.combine(fields.Date.from_string(day), time.max if end else time.min))
            return local.astimezone(pytz.utc).replace(tzinfo=None)

        return to_utc(options['date']['date_from'], False), to_utc(options['date']['date_to'], True)

    def _isl_local_date(self, value):
        return fields.Datetime.context_timestamp(self, value).date() if value else None

    def _isl_location_warehouses(self, options):
        """{location id: warehouse id} for the internal and transit locations of the selected warehouses."""
        domain = [('company_id', 'in', self.env.companies.ids)]
        if options.get('isl_warehouse_ids'):
            domain.append(('id', 'in', options['isl_warehouse_ids']))
        warehouses = self.env['stock.warehouse'].search(domain)
        locations = self.env['stock.location'].with_context(active_test=False).search([
            ('warehouse_id', 'in', warehouses.ids), ('usage', 'in', ('internal', 'transit'))])
        return {location.id: location.warehouse_id.id for location in locations}

    def _isl_product_ids(self, options):
        """Selected product ids, or None for all products."""
        product_ids = set(options.get('isl_product_ids') or [])
        if options.get('isl_categ_ids'):
            product_ids |= set(self.env['product.product'].with_context(active_test=False).search(
                [('categ_id', 'child_of', options['isl_categ_ids'])]).ids)
            return list(product_ids)
        return list(product_ids) or None

    def _isl_move_lines(self, options, location_ids, date_to=None):
        """Done move lines entering or leaving the given locations, oldest first."""
        product_ids = self._isl_product_ids(options)
        self.env['stock.move.line'].flush_model()
        self.env['stock.move'].flush_model()
        self.env.cr.execute(SQL(
            """SELECT ml.product_id, ml.lot_id, ml.quantity_product_uom AS qty, ml.date,
                      ml.location_id, ml.location_dest_id, m.reference, m.picking_id, m.picking_type_id, m.is_inventory
                 FROM stock_move_line ml
                 JOIN stock_move m ON m.id = ml.move_id
                WHERE ml.state = 'done'
                  AND (ml.location_id = ANY(%(locations)s) OR ml.location_dest_id = ANY(%(locations)s))
                  %(date)s %(products)s
             ORDER BY ml.date, ml.id""",
            locations=list(location_ids),
            date=SQL("AND ml.date <= %s", date_to) if date_to else SQL(""),
            products=SQL("AND ml.product_id = ANY(%s)", product_ids) if product_ids is not None else SQL(""),
        ))
        rows = self.env.cr.dictfetchall()
        type_names = {t.id: t.name for t in self.env['stock.picking.type'].browse(
            {r['picking_type_id'] for r in rows if r['picking_type_id']})}
        lots = self.env['stock.lot'].browse({r['lot_id'] for r in rows if r['lot_id']})
        lot_info = {lot.id: (lot.name, self._isl_local_date(lot.expiration_date)) for lot in lots}
        for row in rows:
            row['doc_type'] = type_names.get(row['picking_type_id']) or (
                self.env._("Inventory Adjustment") if row['is_inventory'] else self.env._("Other"))
            row['lot'], row['expiry'] = lot_info.get(row['lot_id'], (None, None))
        return rows

    def _isl_quants(self, options, location_ids):
        domain = [('location_id', 'in', list(location_ids)), ('quantity', '!=', 0)]
        product_ids = self._isl_product_ids(options)
        if product_ids is not None:
            domain.append(('product_id', 'in', product_ids))
        return self.env['stock.quant'].search(domain)

    def _isl_unit_cost(self, product_ids):
        return {p.id: p.standard_price for p in self.env['product.product'].browse(product_ids)}

    def _isl_uom_names(self, product_ids):
        return {p.id: p.uom_id.name for p in self.env['product.product'].browse(product_ids)}


class IslStockAgingHandler(models.AbstractModel):
    _name = 'isl.stock.aging.handler'
    _inherit = ['isl.stock.report.handler']
    _description = "Inventory Aging Summary Handler"
    _isl_dated = False

    def _isl_report_lines(self, report, options):
        loc_wh = self._isl_location_warehouses(options)
        now = fields.Datetime.now()
        totals = defaultdict(lambda: defaultdict(float))
        for quant in self._isl_quants(options, loc_wh):
            row = totals[(quant.location_id.id, quant.product_id.id)]
            days = (now - quant.in_date).days
            row[next((label for limit, label in AGE_BUCKETS if days <= limit), 'age_over')] += quant.quantity
            row['on_hand'] += quant.quantity
        cost = self._isl_unit_cost({product for _location, product in totals})
        rows = [dict(values, warehouse_id=loc_wh[location], location_id=location, product_id=product,
                     value=values['on_hand'] * cost[product])
                for (location, product), values in totals.items()]
        labels = ['on_hand', *(label for _limit, label in AGE_BUCKETS), 'age_over', 'value']
        return self._isl_tree_lines(
            report, options, rows,
            [('warehouse_id', 'stock.warehouse'), ('location_id', 'stock.location'), ('product_id', 'product.product')],
            labels)


class IslStockMovementHandler(models.AbstractModel):
    _name = 'isl.stock.movement.handler'
    _inherit = ['isl.stock.report.handler']
    _description = "Product Movement Report Handler"

    def _isl_report_lines(self, report, options):
        """Receipts into / issues out of each warehouse with running balance; moves inside a warehouse are skipped."""
        start, end = self._isl_period(options)
        loc_wh = self._isl_location_warehouses(options)
        balance = defaultdict(float)
        moves = defaultdict(list)
        for row in self._isl_move_lines(options, loc_wh, end):
            src, dst = loc_wh.get(row['location_id']), loc_wh.get(row['location_dest_id'])
            if src == dst:
                continue
            for warehouse, qty_in, qty_out in ((dst, row['qty'], 0.0), (src, 0.0, row['qty'])):
                if not warehouse:
                    continue
                key = (warehouse, row['product_id'])
                opening = balance[key]
                balance[key] += qty_in - qty_out
                if row['date'] >= start:
                    moves[key].append(dict(row, opening=opening, qty_in=qty_in, qty_out=qty_out, closing=balance[key]))
        uom = self._isl_uom_names({product for _wh, product in balance})
        rows = []
        for (warehouse, product), closing in balance.items():
            period = moves.get((warehouse, product), [])
            if not period and abs(closing) < EPSILON:
                continue
            rows.append({
                'warehouse_id': warehouse, 'product_id': product, 'uom': uom[product],
                'opening': period[0]['opening'] if period else closing,
                'qty_in': sum(m['qty_in'] for m in period), 'qty_out': sum(m['qty_out'] for m in period),
                'closing': closing, '_moves': period})
        return self._isl_tree_lines(
            report, options, rows, [('warehouse_id', 'stock.warehouse'), ('product_id', 'product.product')],
            ['opening', 'qty_in', 'qty_out', 'closing'],
            lambda move: {
                'date': self._isl_local_date(move['date']), 'reference': move['reference'],
                'doc_type': move['doc_type'], 'lot': move['lot'], 'opening': move['opening'],
                'qty_in': move['qty_in'], 'qty_out': move['qty_out'], 'closing': move['closing']})


class IslStockRegisterHandler(models.AbstractModel):
    _name = 'isl.stock.register.handler'
    _inherit = ['isl.stock.report.handler']
    _description = "Product Register Handler"

    def _isl_report_lines(self, report, options):
        """Per location: opening at the start date, each movement with cumulative in / out, closing."""
        start, end = self._isl_period(options)
        loc_wh = self._isl_location_warehouses(options)
        balance = defaultdict(float)
        moves = defaultdict(list)
        for row in self._isl_move_lines(options, loc_wh, end):
            for location, qty_in, qty_out in ((row['location_dest_id'], row['qty'], 0.0),
                                              (row['location_id'], 0.0, row['qty'])):
                if location not in loc_wh:
                    continue
                key = (location, row['product_id'])
                opening = balance[key]
                balance[key] += qty_in - qty_out
                if row['date'] >= start:
                    period = moves[key]
                    cum_in = (period[-1]['cum_in'] if period else 0.0) + qty_in
                    cum_out = (period[-1]['cum_out'] if period else 0.0) + qty_out
                    period.append(dict(row, period_opening=period[0]['period_opening'] if period else opening,
                                       qty_in=qty_in, qty_out=qty_out, cum_in=cum_in, cum_out=cum_out,
                                       closing=balance[key]))
        uom = self._isl_uom_names({product for _location, product in balance})
        rows = []
        for (location, product), closing in balance.items():
            period = moves.get((location, product), [])
            if not period and abs(closing) < EPSILON:
                continue
            rows.append({
                'warehouse_id': loc_wh[location], 'location_id': location, 'product_id': product, 'uom': uom[product],
                'opening': period[0]['period_opening'] if period else closing,
                'qty_in': sum(m['qty_in'] for m in period), 'qty_out': sum(m['qty_out'] for m in period),
                'cum_in': period[-1]['cum_in'] if period else 0.0, 'cum_out': period[-1]['cum_out'] if period else 0.0,
                'closing': closing, '_moves': period})
        return self._isl_tree_lines(
            report, options, rows,
            [('warehouse_id', 'stock.warehouse'), ('location_id', 'stock.location'), ('product_id', 'product.product')],
            ['opening', 'qty_in', 'qty_out', 'closing'],
            lambda move: {
                'date': self._isl_local_date(move['date']), 'reference': move['reference'],
                'doc_type': move['doc_type'], 'lot': move['lot'], 'expiry': move['expiry'],
                'opening': move['period_opening'], 'qty_in': move['qty_in'], 'qty_out': move['qty_out'],
                'cum_in': move['cum_in'], 'cum_out': move['cum_out'], 'closing': move['closing']})


class IslStockStatusHandler(models.AbstractModel):
    _name = 'isl.stock.status.handler'
    _inherit = ['isl.stock.report.handler']
    _description = "Product Stock Status Handler"

    def _isl_report_lines(self, report, options):
        start, end = self._isl_period(options)
        loc_wh = self._isl_location_warehouses(options)
        totals = defaultdict(lambda: {'opening': 0.0, 'qty_in': 0.0, 'qty_out': 0.0})
        for row in self._isl_move_lines(options, loc_wh, end):
            for location, sign in ((row['location_dest_id'], 1), (row['location_id'], -1)):
                if location not in loc_wh:
                    continue
                total = totals[(location, row['product_id'])]
                if row['date'] < start:
                    total['opening'] += sign * row['qty']
                else:
                    total['qty_in' if sign > 0 else 'qty_out'] += row['qty']
        cost = self._isl_unit_cost({product for _location, product in totals})
        rows = []
        for (location, product), total in totals.items():
            closing = total['opening'] + total['qty_in'] - total['qty_out']
            if all(abs(v) < EPSILON for v in (*total.values(), closing)):
                continue
            rows.append(dict(total, warehouse_id=loc_wh[location], location_id=location, product_id=product,
                             closing=closing, value=closing * cost[product]))
        return self._isl_tree_lines(
            report, options, rows,
            [('warehouse_id', 'stock.warehouse'), ('location_id', 'stock.location'), ('product_id', 'product.product')],
            ['opening', 'qty_in', 'qty_out', 'closing', 'value'])


class IslStockProductAgingHandler(models.AbstractModel):
    _name = 'isl.stock.product.aging.handler'
    _inherit = ['isl.stock.report.handler']
    _description = "Products Aging Summary Handler"
    _isl_dated = False

    def _isl_report_lines(self, report, options):
        """Each receipt into a warehouse with the quantity issued from it (first in, first out) and days in stock."""
        loc_wh = self._isl_location_warehouses(options)
        today = fields.Date.context_today(self)
        receipts = defaultdict(list)
        issued = defaultdict(float)
        for row in self._isl_move_lines(options, loc_wh):
            src, dst = loc_wh.get(row['location_id']), loc_wh.get(row['location_dest_id'])
            if src == dst:
                continue
            if dst:
                receipts[(dst, row['product_id'], row['lot_id'])].append(row)
            if src:
                issued[(src, row['product_id'], row['lot_id'])] += row['qty']
        moves = defaultdict(list)
        for (warehouse, product, lot), entries in receipts.items():
            to_issue = issued[(warehouse, product, lot)]
            for entry in entries:
                qty_out = min(entry['qty'], max(to_issue, 0.0))
                to_issue -= qty_out
                moves[(warehouse, product)].append(dict(
                    entry, qty_in=entry['qty'], qty_out=qty_out, balance=entry['qty'] - qty_out,
                    days=(today - self._isl_local_date(entry['date'])).days))
        uom = self._isl_uom_names({product for _wh, product in moves})
        rows = []
        for (warehouse, product), entries in moves.items():
            entries.sort(key=lambda e: e['date'])
            rows.append({
                'warehouse_id': warehouse, 'product_id': product, 'uom': uom[product],
                'qty_in': sum(e['qty_in'] for e in entries), 'qty_out': sum(e['qty_out'] for e in entries),
                'balance': sum(e['balance'] for e in entries), '_moves': entries})
        return self._isl_tree_lines(
            report, options, rows, [('warehouse_id', 'stock.warehouse'), ('product_id', 'product.product')],
            ['qty_in', 'qty_out', 'balance'],
            lambda entry: {
                'date': self._isl_local_date(entry['date']), 'reference': entry['reference'], 'lot': entry['lot'],
                'expiry': entry['expiry'], 'qty_in': entry['qty_in'], 'qty_out': entry['qty_out'],
                'balance': entry['balance'], 'days': entry['days']})


class IslStockWarehouseRegisterHandler(models.AbstractModel):
    _name = 'isl.stock.warehouse.register.handler'
    _inherit = ['isl.stock.report.handler']
    _description = "Warehouse Register Handler"
    _isl_dated = False

    def _isl_report_lines(self, report, options):
        loc_wh = self._isl_location_warehouses(options)
        totals = defaultdict(lambda: defaultdict(float))
        for quant in self._isl_quants(options, loc_wh):
            total = totals[(loc_wh[quant.location_id.id], quant.product_id.id)]
            total['on_hand'] += quant.quantity
            use = 'staging' if quant.location_id.usage == 'transit' else quant.location_id.isl_stock_use
            if use == 'staging':
                total['staging'] += quant.quantity
            elif use == 'unusable':
                total['unusable'] += quant.quantity
            else:
                total['reserved'] += quant.reserved_quantity
        rows = [dict(total, warehouse_id=warehouse, product_id=product,
                     available=total['on_hand'] - total['staging'] - total['unusable'] - total['reserved'])
                for (warehouse, product), total in totals.items()]
        return self._isl_tree_lines(
            report, options, rows, [('warehouse_id', 'stock.warehouse'), ('product_id', 'product.product')],
            ['on_hand', 'reserved', 'staging', 'unusable', 'available'])


class IslStockDwellHandler(models.AbstractModel):
    _name = 'isl.stock.dwell.handler'
    _inherit = ['isl.stock.report.handler']
    _description = "Product Warehouse Stay Handler"

    def _isl_report_lines(self, report, options):
        """Stays of a product / lot in a warehouse: from the moment stock enters until it is fully out."""
        start, end = self._isl_period(options)
        loc_wh = self._isl_location_warehouses(options)
        balance = defaultdict(float)
        open_stays, last_stay, stays = {}, {}, []
        for row in self._isl_move_lines(options, loc_wh, end):
            src, dst = loc_wh.get(row['location_id']), loc_wh.get(row['location_dest_id'])
            if src == dst:
                continue
            for warehouse, delta in ((dst, row['qty']), (src, -row['qty'])):
                if not warehouse:
                    continue
                key = (warehouse, row['product_id'], row['lot_id'])
                before = balance[key]
                balance[key] += delta
                if before <= EPSILON < balance[key]:
                    if key in last_stay:
                        last_stay[key]['next_entry'] = row['date']
                    stay = dict(row, key=key, entry=row['date'], exit=None, next_entry=None)
                    open_stays[key] = last_stay[key] = stay
                    stays.append(stay)
                elif balance[key] <= EPSILON < before and key in open_stays:
                    open_stays.pop(key)['exit'] = row['date']
        now = fields.Datetime.now()
        moves = defaultdict(list)
        for stay in stays:
            if stay['entry'] > end or (stay['exit'] and stay['exit'] < start):
                continue
            stay['days'] = ((stay['exit'] or now) - stay['entry']).days
            stay['days_outside'] = ((stay['next_entry'] or now) - stay['exit']).days if stay['exit'] else 0
            moves[stay['key'][:2]].append(stay)
        rows = [{'warehouse_id': warehouse, 'product_id': product, '_moves': entries}
                for (warehouse, product), entries in moves.items()]
        return self._isl_tree_lines(
            report, options, rows, [('warehouse_id', 'stock.warehouse'), ('product_id', 'product.product')], [],
            lambda stay: {
                'lot': stay['lot'], 'entry_date': self._isl_local_date(stay['entry']),
                'exit_date': self._isl_local_date(stay['exit']), 'days': stay['days'],
                'days_outside': stay['days_outside']})
