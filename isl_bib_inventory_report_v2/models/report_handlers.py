from odoo import fields, models
from odoo.tools import SQL

from odoo.addons.isl_bib_report_engine.models.report_engine import AGE_BUCKETS, EPSILON

WH = ('warehouse_id', 'stock.warehouse')
LOC = ('location_id', 'stock.location')
PRODUCT = ('product_id', 'product.product')


class IslInv2AgingHandler(models.AbstractModel):
    _name = 'isl.inv2.aging.handler'
    _inherit = ['isl.inv2.report.engine']
    _description = "Inventory Aging Summary Handler (SQL)"
    _isl_dated = False
    _isl_levels = [WH, LOC, PRODUCT]
    _isl_sum_labels = ['on_hand', *(label for _limit, label in AGE_BUCKETS), 'age_over', 'value']

    def _isl_grain_sql(self, ctx):
        """On-hand quantity of each location split by age.

        The age is counted from the receipt into the warehouse, first in first out: the receipts still in
        stock (layers) are laid end to end per warehouse / product / lot, so are the positive quants (oldest
        first), and each quant takes the part of the layers it overlaps. What no layer covers (stock without
        move history, negative stock) is aged from the quant's own date. The location is not limited at the
        source: the layers of a warehouse are shared by all its locations.
        """
        age = SQL.identifier('p', 'age')
        buckets = SQL(", ").join(
            SQL("COALESCE(SUM(p.qty) FILTER (WHERE p.bucketed AND %s), 0) AS %s", cond, SQL.identifier(label))
            for label, cond in self._isl_age_filters_sql(age))
        return SQL(
            """WITH %(flows)s, %(receipts)s,
               layers AS (
                   SELECT warehouse_id, product_id, lot_key, date, balance,
                          SUM(balance) OVER (PARTITION BY warehouse_id, product_id, lot_key
                                             ORDER BY date, ml_id ROWS UNBOUNDED PRECEDING) AS l_end
                     FROM receipts WHERE balance > %(eps)s
               ),
               quants AS (
                   SELECT q.id, q.location_id, l.warehouse_id, q.product_id, COALESCE(q.lot_id, 0) AS lot_key,
                          q.quantity::float8 AS qty, COALESCE(q.in_date, q.create_date) AS in_date
                     FROM stock_quant q
                     JOIN loc l ON l.id = q.location_id
                    WHERE q.quantity != 0 %(products)s
               ),
               qc AS (
                   SELECT quants.*,
                          SUM(GREATEST(qty, 0)) OVER (PARTITION BY warehouse_id, product_id, lot_key
                                                      ORDER BY in_date, id ROWS UNBOUNDED PRECEDING) AS q_end
                     FROM quants
               ),
               alloc AS (
                   SELECT qc.id AS quant_id, qc.location_id, qc.warehouse_id, qc.product_id, ly.date AS age_date,
                          LEAST(qc.q_end, ly.l_end) - GREATEST(qc.q_end - qc.qty, ly.l_end - ly.balance) AS qty
                     FROM qc
                     JOIN layers ly ON ly.warehouse_id = qc.warehouse_id AND ly.product_id = qc.product_id
                                   AND ly.lot_key = qc.lot_key
                                   AND ly.l_end - ly.balance < qc.q_end AND ly.l_end > qc.q_end - qc.qty
                    WHERE qc.qty > 0
               ),
               pieces AS (
                   SELECT location_id, warehouse_id, product_id, age_date, qty, TRUE AS bucketed FROM alloc
                   UNION ALL
                   SELECT qc.location_id, qc.warehouse_id, qc.product_id, qc.in_date,
                          qc.qty - COALESCE(a.taken, 0), ABS(qc.qty - COALESCE(a.taken, 0)) > %(eps)s
                     FROM qc
                LEFT JOIN (SELECT quant_id, SUM(qty) AS taken FROM alloc GROUP BY quant_id) a ON a.quant_id = qc.id
               )
               SELECT p.warehouse_id, p.location_id, p.product_id, SUM(p.qty) AS on_hand, %(buckets)s,
                      SUM(p.qty) * %(cost)s AS value, 0 AS doc_count
                 FROM (SELECT pieces.*, %(today)s - %(local_date)s AS age FROM pieces) p
                 JOIN product_product pp ON pp.id = p.product_id
             GROUP BY p.warehouse_id, p.location_id, p.product_id, pp.id""",
            flows=self._isl_flows_cte(ctx),
            receipts=self._isl_receipts_cte(),
            eps=EPSILON,
            products=SQL("AND q.product_id = ANY(%s)", ctx['product_ids']) if ctx['product_ids'] is not None
            else SQL(""),
            buckets=buckets,
            cost=self._isl_cost_sql('pp'),
            today=ctx['today'],
            local_date=self._isl_local_date_sql(ctx, SQL.identifier('pieces', 'age_date')),
        )


class IslInv2MovementHandler(models.AbstractModel):
    _name = 'isl.inv2.movement.handler'
    _inherit = ['isl.inv2.report.engine']
    _description = "Product Movement Report Handler (SQL)"
    _isl_levels = [WH, PRODUCT]
    _isl_sum_labels = ['opening', 'qty_in', 'qty_out', 'closing']
    _isl_has_documents = True

    def _isl_grain_sql(self, ctx):
        """Receipts into / issues out of each warehouse; moves inside a warehouse are skipped."""
        return SQL(
            """WITH %(flows)s
               SELECT warehouse_id, product_id,
                      COALESCE(SUM(qty) FILTER (WHERE date < %(start)s), 0) AS opening,
                      COALESCE(SUM(qty) FILTER (WHERE date >= %(start)s AND side = 0), 0) AS qty_in,
                      COALESCE(-SUM(qty) FILTER (WHERE date >= %(start)s AND side = 1), 0) AS qty_out,
                      SUM(qty) AS closing,
                      COUNT(*) FILTER (WHERE date >= %(start)s) AS doc_count
                 FROM flows
                WHERE other_wh IS DISTINCT FROM warehouse_id
             GROUP BY warehouse_id, product_id
               HAVING COUNT(*) FILTER (WHERE date >= %(start)s) > 0 OR ABS(SUM(qty)) >= %(eps)s""",
            flows=self._isl_flows_cte(ctx, ctx['end']), start=ctx['start'], eps=EPSILON)

    def _isl_documents_sql(self, ctx):
        """Each movement of the period with the balance before and after it (running sum after the opening)."""
        return SQL(
            """WITH %(flows)s,
               f AS (SELECT * FROM flows WHERE other_wh IS DISTINCT FROM warehouse_id),
               op AS (SELECT warehouse_id, product_id, SUM(qty) AS opening FROM f WHERE date < %(start)s
                      GROUP BY warehouse_id, product_id),
               p AS (
                   SELECT f.*, COALESCE(op.opening, 0) + SUM(f.qty) OVER (
                              PARTITION BY f.warehouse_id, f.product_id
                              ORDER BY f.date, f.ml_id, f.side ROWS UNBOUNDED PRECEDING) AS closing
                     FROM f LEFT JOIN op ON op.warehouse_id = f.warehouse_id AND op.product_id = f.product_id
                    WHERE f.date >= %(start)s
               )
               SELECT p.warehouse_id, p.product_id, p.date AS o_date, p.ml_id AS o_id, p.side AS o_side,
                      p.lot_key, p.closing - p.qty AS opening,
                      CASE WHEN p.side = 0 THEN p.qty ELSE 0 END AS qty_in,
                      CASE WHEN p.side = 1 THEN -p.qty ELSE 0 END AS qty_out,
                      p.closing, %(move)s
                 FROM p JOIN stock_move m ON m.id = p.move_id""",
            flows=self._isl_flows_cte(ctx, ctx['end']), start=ctx['start'],
            move=self._isl_document_columns_sql('m'))

    def _isl_document_values(self, ctx, row):
        return {'date': self._isl_local_date(row['o_date']), 'reference': row['reference'],
                'doc_type': row['doc_type'], 'lot': row['lot'], 'opening': row['opening'],
                'qty_in': row['qty_in'], 'qty_out': row['qty_out'], 'closing': row['closing']}


class IslInv2RegisterHandler(models.AbstractModel):
    _name = 'isl.inv2.register.handler'
    _inherit = ['isl.inv2.report.engine']
    _description = "Product Register Handler (SQL)"
    _isl_levels = [WH, LOC, PRODUCT]
    _isl_sum_labels = ['opening', 'qty_in', 'qty_out', 'closing']
    _isl_leaf_labels = ['cum_in', 'cum_out']
    _isl_has_documents = True
    _isl_location_scope = True

    def _isl_grain_sql(self, ctx):
        """Per location: opening at the start date, in / out of the period, closing."""
        return SQL(
            """WITH %(flows)s
               SELECT warehouse_id, location_id, product_id,
                      COALESCE(SUM(qty) FILTER (WHERE date < %(start)s), 0) AS opening,
                      COALESCE(SUM(qty) FILTER (WHERE date >= %(start)s AND side = 0), 0) AS qty_in,
                      COALESCE(-SUM(qty) FILTER (WHERE date >= %(start)s AND side = 1), 0) AS qty_out,
                      COALESCE(SUM(qty) FILTER (WHERE date >= %(start)s AND side = 0), 0) AS cum_in,
                      COALESCE(-SUM(qty) FILTER (WHERE date >= %(start)s AND side = 1), 0) AS cum_out,
                      SUM(qty) AS closing,
                      COUNT(*) FILTER (WHERE date >= %(start)s) AS doc_count
                 FROM flows
             GROUP BY warehouse_id, location_id, product_id
               HAVING COUNT(*) FILTER (WHERE date >= %(start)s) > 0 OR ABS(SUM(qty)) >= %(eps)s""",
            flows=self._isl_flows_cte(ctx, ctx['end']), start=ctx['start'], eps=EPSILON)

    def _isl_documents_sql(self, ctx):
        """Each movement of the period with the cumulative in / out of the period and the running balance."""
        window = SQL("PARTITION BY f.location_id, f.product_id ORDER BY f.date, f.ml_id, f.side ROWS UNBOUNDED PRECEDING")
        return SQL(
            """WITH %(flows)s,
               op AS (SELECT location_id, product_id, SUM(qty) AS opening FROM flows WHERE date < %(start)s
                      GROUP BY location_id, product_id)
               SELECT f.warehouse_id, f.location_id, f.product_id, f.date AS o_date, f.ml_id AS o_id, f.side AS o_side,
                      f.lot_key, COALESCE(op.opening, 0) AS opening,
                      CASE WHEN f.side = 0 THEN f.qty ELSE 0 END AS qty_in,
                      CASE WHEN f.side = 1 THEN -f.qty ELSE 0 END AS qty_out,
                      SUM(CASE WHEN f.side = 0 THEN f.qty ELSE 0 END) OVER (%(window)s) AS cum_in,
                      SUM(CASE WHEN f.side = 1 THEN -f.qty ELSE 0 END) OVER (%(window)s) AS cum_out,
                      COALESCE(op.opening, 0) + SUM(f.qty) OVER (%(window)s) AS closing,
                      %(move)s
                 FROM flows f
                 JOIN stock_move m ON m.id = f.move_id
            LEFT JOIN op ON op.location_id = f.location_id AND op.product_id = f.product_id
                WHERE f.date >= %(start)s""",
            flows=self._isl_flows_cte(ctx, ctx['end']), start=ctx['start'], window=window,
            move=self._isl_document_columns_sql('m'))

    def _isl_document_values(self, ctx, row):
        return {'date': self._isl_local_date(row['o_date']), 'reference': row['reference'],
                'doc_type': row['doc_type'], 'lot': row['lot'], 'expiry': row['expiry'],
                'opening': row['opening'], 'qty_in': row['qty_in'], 'qty_out': row['qty_out'],
                'cum_in': row['cum_in'], 'cum_out': row['cum_out'], 'closing': row['closing']}


class IslInv2StatusHandler(models.AbstractModel):
    _name = 'isl.inv2.status.handler'
    _inherit = ['isl.inv2.report.engine']
    _description = "Product Stock Status Handler (SQL)"
    _isl_levels = [WH, LOC, PRODUCT]
    _isl_sum_labels = ['opening', 'qty_in', 'qty_out', 'closing', 'value']
    _isl_location_scope = True

    def _isl_grain_sql(self, ctx):
        return SQL(
            """WITH %(flows)s,
               g AS (
                   SELECT warehouse_id, location_id, product_id,
                          COALESCE(SUM(qty) FILTER (WHERE date < %(start)s), 0) AS opening,
                          COALESCE(SUM(qty) FILTER (WHERE date >= %(start)s AND side = 0), 0) AS qty_in,
                          COALESCE(-SUM(qty) FILTER (WHERE date >= %(start)s AND side = 1), 0) AS qty_out,
                          SUM(qty) AS closing
                     FROM flows
                 GROUP BY warehouse_id, location_id, product_id
               )
               SELECT g.*, g.closing * %(cost)s AS value, 0 AS doc_count
                 FROM g JOIN product_product pp ON pp.id = g.product_id
                WHERE ABS(g.opening) >= %(eps)s OR ABS(g.qty_in) >= %(eps)s OR ABS(g.qty_out) >= %(eps)s
                   OR ABS(g.closing) >= %(eps)s""",
            flows=self._isl_flows_cte(ctx, ctx['end']), start=ctx['start'], eps=EPSILON,
            cost=self._isl_cost_sql('pp'))


class IslInv2ProductAgingHandler(models.AbstractModel):
    _name = 'isl.inv2.product.aging.handler'
    _inherit = ['isl.inv2.report.engine']
    _description = "Products Aging Summary Handler (SQL)"
    _isl_dated = False
    _isl_levels = [WH, PRODUCT]
    _isl_sum_labels = ['qty_in', 'qty_out', 'balance']
    _isl_has_documents = True

    def _isl_grain_sql(self, ctx):
        """Receipts into each warehouse with the quantity issued from them (first in, first out)."""
        return SQL(
            """WITH %(flows)s, %(receipts)s
               SELECT warehouse_id, product_id, SUM(qty) AS qty_in, SUM(qty - balance) AS qty_out,
                      SUM(balance) AS balance, COUNT(*) AS doc_count
                 FROM receipts
             GROUP BY warehouse_id, product_id""",
            flows=self._isl_flows_cte(ctx), receipts=self._isl_receipts_cte())

    def _isl_documents_sql(self, ctx):
        return SQL(
            """WITH %(flows)s, %(receipts)s
               SELECT r.warehouse_id, r.product_id, r.date AS o_date, r.ml_id AS o_id, r.side AS o_side, r.lot_key,
                      r.qty AS qty_in, r.qty - r.balance AS qty_out, r.balance,
                      %(today)s - %(local_date)s AS days, %(move)s
                 FROM receipts r JOIN stock_move m ON m.id = r.move_id""",
            flows=self._isl_flows_cte(ctx), receipts=self._isl_receipts_cte(), today=ctx['today'],
            local_date=self._isl_local_date_sql(ctx, SQL.identifier('r', 'date')),
            move=self._isl_document_columns_sql('m'))

    def _isl_document_values(self, ctx, row):
        return {'date': self._isl_local_date(row['o_date']), 'reference': row['reference'], 'lot': row['lot'],
                'expiry': row['expiry'], 'qty_in': row['qty_in'], 'qty_out': row['qty_out'],
                'balance': row['balance'], 'days': row['days']}


class IslInv2WarehouseRegisterHandler(models.AbstractModel):
    _name = 'isl.inv2.warehouse.register.handler'
    _inherit = ['isl.inv2.report.engine']
    _description = "Warehouse Register Handler (SQL)"
    _isl_dated = False
    _isl_levels = [WH, PRODUCT]
    _isl_sum_labels = ['on_hand', 'reserved', 'staging', 'unusable', 'available']

    def _isl_grain_sql(self, ctx):
        """Current stock per warehouse: staging (transit or staging locations), unusable, reserved, available."""
        usable = SQL("l.stock_use NOT IN ('staging', 'unusable')")
        return SQL(
            """WITH %(loc)s
               SELECT l.warehouse_id, q.product_id,
                      SUM(q.quantity) AS on_hand,
                      COALESCE(SUM(q.reserved_quantity) FILTER (WHERE %(usable)s), 0) AS reserved,
                      COALESCE(SUM(q.quantity) FILTER (WHERE l.stock_use = 'staging'), 0) AS staging,
                      COALESCE(SUM(q.quantity) FILTER (WHERE l.stock_use = 'unusable'), 0) AS unusable,
                      COALESCE(SUM(q.quantity - q.reserved_quantity) FILTER (WHERE %(usable)s), 0) AS available,
                      0 AS doc_count
                 FROM stock_quant q
                 JOIN loc l ON l.id = q.location_id
                WHERE q.quantity != 0 %(products)s
             GROUP BY l.warehouse_id, q.product_id""",
            loc=self._isl_loc_cte(ctx), usable=usable,
            products=SQL("AND q.product_id = ANY(%s)", ctx['product_ids']) if ctx['product_ids'] is not None
            else SQL(""))


class IslInv2DwellHandler(models.AbstractModel):
    _name = 'isl.inv2.dwell.handler'
    _inherit = ['isl.inv2.report.engine']
    _description = "Product Warehouse Stay Handler (SQL)"
    _isl_levels = [WH, PRODUCT]
    _isl_has_documents = True

    def _isl_stays_sql(self, ctx):
        """Stays of a product / lot in a warehouse: from the moment its stock rises above zero until it is
        back to zero. A stay is kept when it overlaps the period."""
        order = SQL("ORDER BY date, ml_id, side ROWS UNBOUNDED PRECEDING")
        return SQL(
            """WITH %(flows)s,
               ev AS (
                   SELECT f.*, SUM(qty) OVER (PARTITION BY warehouse_id, product_id, lot_key %(order)s) AS bal
                     FROM flows f WHERE other_wh IS DISTINCT FROM warehouse_id
               ),
               marks AS (
                   SELECT ev.*, (bal - qty <= %(eps)s AND bal > %(eps)s) AS is_entry,
                          (bal <= %(eps)s AND bal - qty > %(eps)s) AS is_exit
                     FROM ev
               ),
               numbered AS (
                   SELECT marks.*, SUM(is_entry::int) OVER (PARTITION BY warehouse_id, product_id, lot_key %(order)s)
                          AS stay_no
                     FROM marks
               ),
               stays AS (
                   SELECT warehouse_id, product_id, lot_key, stay_no,
                          MIN(date) FILTER (WHERE is_entry) AS entry,
                          MIN(date) FILTER (WHERE is_exit) AS exit,
                          (ARRAY_AGG(ml_id ORDER BY date, ml_id, side) FILTER (WHERE is_entry))[1] AS entry_ml,
                          (ARRAY_AGG(move_id ORDER BY date, ml_id, side) FILTER (WHERE is_entry))[1] AS entry_move
                     FROM numbered WHERE stay_no > 0
                 GROUP BY warehouse_id, product_id, lot_key, stay_no
               ),
               stays_next AS (
                   SELECT stays.*, LEAD(entry) OVER (PARTITION BY warehouse_id, product_id, lot_key
                                                     ORDER BY stay_no) AS next_entry
                     FROM stays
               )
               SELECT * FROM stays_next WHERE exit IS NULL OR exit >= %(start)s""",
            flows=self._isl_flows_cte(ctx, ctx['end']), order=order, eps=EPSILON, start=ctx['start'])

    def _isl_grain_sql(self, ctx):
        return SQL("SELECT warehouse_id, product_id, COUNT(*) AS doc_count FROM (%s) s GROUP BY warehouse_id, product_id",
                   self._isl_stays_sql(ctx))

    def _isl_documents_sql(self, ctx):
        return SQL(
            """SELECT s.warehouse_id, s.product_id, s.entry AS o_date, s.entry_ml AS o_id, s.stay_no AS o_side,
                      s.lot_key, s.entry, s.exit, s.next_entry, %(move)s
                 FROM (%(stays)s) s JOIN stock_move m ON m.id = s.entry_move""",
            stays=self._isl_stays_sql(ctx), move=self._isl_document_columns_sql('m'))

    def _isl_document_values(self, ctx, row):
        # a stay still open at the end of the period is counted up to that end, not up to today
        cutoff = min(fields.Datetime.now(), ctx['end'])
        return {'lot': row['lot'], 'entry_date': self._isl_local_date(row['entry']),
                'exit_date': self._isl_local_date(row['exit']),
                'days': ((row['exit'] or cutoff) - row['entry']).days,
                'days_outside': ((row['next_entry'] or cutoff) - row['exit']).days if row['exit'] else 0}
