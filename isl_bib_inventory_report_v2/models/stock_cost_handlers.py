from odoo import models
from odoo.tools import SQL

from .report_handlers import LOC, PRODUCT, WH

CATEG = ('categ_id', 'product.category')


class IslInv2CostSummaryHandler(models.AbstractModel):
    """BRD report #11 Inventory Cost Summary: current stock per SKU with unit cost and total."""
    _name = 'isl.inv2.cost.summary.handler'
    _inherit = ['isl.inv2.report.engine']
    _description = "Inventory Cost Summary Handler (SQL)"
    _isl_dated = False
    _isl_levels = [PRODUCT]
    _isl_sum_labels = ['qty', 'value']
    _isl_leaf_labels = ['unit_cost']

    def _isl_grain_sql(self, ctx):
        """Stock of the internal and transit locations of the selected warehouses, valued at the product cost."""
        return SQL(
            """WITH %(loc)s
               SELECT q.product_id, t.categ_id, SUM(q.quantity) AS qty, %(cost)s AS unit_cost,
                      SUM(q.quantity) * %(cost)s AS value, 0 AS doc_count
                 FROM stock_quant q
                 JOIN loc l ON l.id = q.location_id
                 JOIN product_product pp ON pp.id = q.product_id
                 JOIN product_template t ON t.id = pp.product_tmpl_id
                WHERE q.quantity != 0 %(products)s
             GROUP BY q.product_id, t.categ_id, pp.id""",
            loc=self._isl_loc_cte(ctx), cost=self._isl_cost_sql('pp'),
            products=SQL("AND q.product_id = ANY(%s)", ctx['product_ids']) if ctx['product_ids'] is not None
            else SQL(""))


class IslInv2ItemCostingHandler(models.AbstractModel):
    """BRD report #12 Item Costing: current stock and cost by Product Category > Product."""
    _name = 'isl.inv2.item.costing.handler'
    _inherit = ['isl.inv2.cost.summary.handler']
    _description = "Item Costing Handler (SQL)"
    _isl_levels = [CATEG, PRODUCT]


class IslInv2LocatorHandler(models.AbstractModel):
    """BRD report #13 Locator Stock List: Warehouse > Location > Product, unfolding into batches."""
    _name = 'isl.inv2.locator.handler'
    _inherit = ['isl.inv2.report.engine']
    _description = "Locator Stock List Handler (SQL)"
    _isl_dated = False
    _isl_levels = [WH, LOC, PRODUCT]
    _isl_sum_labels = ['qty']
    _isl_has_documents = True
    _isl_location_scope = True

    def _isl_lots_cte(self, ctx):
        """CTE `lots`: stock per location / product / lot; has_lot tells if the product line unfolds."""
        return SQL(
            """%(loc)s,
               lots AS (
                   SELECT l.warehouse_id, q.location_id, q.product_id, COALESCE(q.lot_id, 0) AS lot_key,
                          SUM(q.quantity) AS qty,
                          BOOL_OR(q.lot_id IS NOT NULL) OVER (PARTITION BY q.location_id, q.product_id) AS has_lot
                     FROM stock_quant q
                     JOIN loc l ON l.id = q.location_id
                    WHERE q.quantity != 0 %(products)s
                 GROUP BY l.warehouse_id, q.location_id, q.product_id, COALESCE(q.lot_id, 0), q.lot_id
               )""",
            loc=self._isl_loc_cte(ctx),
            products=SQL("AND q.product_id = ANY(%s)", ctx['product_ids']) if ctx['product_ids'] is not None
            else SQL(""))

    def _isl_grain_sql(self, ctx):
        return SQL(
            """WITH %(lots)s
               SELECT warehouse_id, location_id, product_id, SUM(qty) AS qty,
                      COUNT(*) FILTER (WHERE has_lot) AS doc_count
                 FROM lots
             GROUP BY warehouse_id, location_id, product_id""",
            lots=self._isl_lots_cte(ctx))

    def _isl_documents_sql(self, ctx):
        """One line per batch of a lot-tracked product, earliest expiry first; untracked products do not unfold."""
        return SQL(
            """WITH %(lots)s
               SELECT lots.warehouse_id, lots.location_id, lots.product_id, lots.lot_key, lots.qty,
                      NULL::timestamp AS o_date,
                      ROW_NUMBER() OVER (PARTITION BY lots.location_id, lots.product_id
                                         ORDER BY sl.expiration_date NULLS LAST, sl.name NULLS LAST) AS o_id,
                      lots.lot_key AS o_side, sl.isl_mfg_date AS mfg_date, sl.name AS reference,
                      NULL::int AS picking_id, NULL::int AS picking_type_id, FALSE AS is_inventory
                 FROM lots
            LEFT JOIN stock_lot sl ON sl.id = NULLIF(lots.lot_key, 0)
                WHERE lots.has_lot""",
            lots=self._isl_lots_cte(ctx))

    def _isl_enrich_documents(self, rows):
        rows = super()._isl_enrich_documents(rows)
        for row in rows:
            row['doc_type'] = self.env._("No Batch / Lot")
        return rows

    def _isl_document_values(self, ctx, row):
        return {'mfg_date': row['mfg_date'], 'expiry': row['expiry'], 'qty': row['qty']}


class IslInv2ProductListHandler(models.AbstractModel):
    """BRD report #16 Products List by Category / Group: the product master, Category > Product,
    with SKU / Product Name, Barcode, Type and UoM. No stock figures, so it is not dated."""
    _name = 'isl.inv2.product.list.handler'
    _inherit = ['isl.inv2.report.engine']
    _description = "Products List by Category Handler (SQL)"
    _isl_dated = False
    _isl_levels = [CATEG, PRODUCT]
    _isl_sum_labels = []
    _isl_leaf_labels = []

    def _isl_grain_sql(self, ctx):
        return SQL(
            """SELECT t.categ_id, pp.id AS product_id, 0 AS doc_count
                 FROM product_product pp
                 JOIN product_template t ON t.id = pp.product_tmpl_id
                WHERE pp.active %(products)s""",
            products=SQL("AND pp.id = ANY(%s)", ctx['product_ids']) if ctx['product_ids'] is not None else SQL(""))


class IslInv2LotHandler(models.AbstractModel):
    """BRD report #26 Lot / Batch Stock: Product > Lot / Serial Number with expiry, manufacturing date, UoM and qty.
    Current stock of the internal and transit locations of the selected warehouses; not dated."""
    _name = 'isl.inv2.lot.handler'
    _inherit = ['isl.inv2.report.engine']
    _description = "Lots / Serial Numbers Handler (SQL)"
    _isl_dated = False
    _isl_levels = [PRODUCT]
    _isl_sum_labels = ['qty']
    _isl_has_documents = True

    def _isl_grain_sql(self, ctx):
        return SQL(
            """WITH %(loc)s
               SELECT q.product_id, SUM(q.quantity) AS qty,
                      COUNT(DISTINCT q.lot_id) FILTER (WHERE q.lot_id IS NOT NULL) AS doc_count
                 FROM stock_quant q
                 JOIN loc l ON l.id = q.location_id
                WHERE q.quantity != 0 %(products)s
             GROUP BY q.product_id""",
            loc=self._isl_loc_cte(ctx),
            products=SQL("AND q.product_id = ANY(%s)", ctx['product_ids']) if ctx['product_ids'] is not None
            else SQL(""))

    def _isl_documents_sql(self, ctx):
        """One line per lot / serial number of a product."""
        return SQL(
            """WITH %(loc)s
               SELECT q.product_id, q.lot_id AS lot_key, q.lot_id AS o_id, 0 AS o_side,
                      SUM(q.quantity) AS qty, NULL::timestamp AS o_date,
                      NULL::int AS picking_id, NULL::int AS picking_type_id, FALSE AS is_inventory,
                      NULL::varchar AS reference
                 FROM stock_quant q
                 JOIN loc l ON l.id = q.location_id
                WHERE q.quantity != 0 AND q.lot_id IS NOT NULL %(products)s
             GROUP BY q.product_id, q.lot_id""",
            loc=self._isl_loc_cte(ctx),
            products=SQL("AND q.product_id = ANY(%s)", ctx['product_ids']) if ctx['product_ids'] is not None
            else SQL(""))

    def _isl_enrich_documents(self, rows):
        rows = super()._isl_enrich_documents(rows)
        lots = self.env['stock.lot'].browse({row['lot_key'] for row in rows if row['lot_key']})
        mfg = {lot.id: lot.isl_mfg_date for lot in lots}
        products = self.env['product.product'].browse({row['product_id'] for row in rows})
        uom = {p.id: p.uom_id.name for p in products}
        for row in rows:
            row['doc_type'] = ''
            row['reference'] = row['lot']
            row['mfg_date'] = mfg.get(row['lot_key'])
            row['uom'] = uom.get(row['product_id'], '')
        return rows

    def _isl_document_values(self, ctx, row):
        return {'expiry': row['expiry'], 'mfg_date': row['mfg_date'], 'uom': row['uom'], 'qty': row['qty']}


class IslInv2StockOnHandHandler(models.AbstractModel):
    """BRD report #24 Stock on Hand: quantity per product and location, grouped by warehouse. Not dated."""
    _name = 'isl.inv2.stock.on.hand.handler'
    _inherit = ['isl.inv2.report.engine']
    _description = "Stock on Hand Handler (SQL)"
    _isl_dated = False
    _isl_levels = [WH, LOC, PRODUCT]
    _isl_sum_labels = ['qty']
    _isl_location_scope = True

    def _isl_grain_sql(self, ctx):
        return SQL(
            """WITH %(loc)s
               SELECT l.warehouse_id, q.location_id, q.product_id, SUM(q.quantity) AS qty, 0 AS doc_count
                 FROM stock_quant q
                 JOIN loc l ON l.id = q.location_id
                WHERE q.quantity != 0 %(products)s
             GROUP BY l.warehouse_id, q.location_id, q.product_id""",
            loc=self._isl_loc_cte(ctx),
            products=SQL("AND q.product_id = ANY(%s)", ctx['product_ids']) if ctx['product_ids'] is not None
            else SQL(""))


class IslInv2ValuationHandler(models.AbstractModel):
    """BRD report #28 Inventory Valuation: quantity, unit cost and value per product, grouped by warehouse. Not dated."""
    _name = 'isl.inv2.valuation.handler'
    _inherit = ['isl.inv2.report.engine']
    _description = "Inventory Valuation Handler (SQL)"
    _isl_dated = False
    _isl_levels = [WH, PRODUCT]
    _isl_sum_labels = ['qty', 'value']
    _isl_leaf_labels = ['unit_cost']

    def _isl_grain_sql(self, ctx):
        return SQL(
            """WITH %(loc)s
               SELECT l.warehouse_id, q.product_id, SUM(q.quantity) AS qty, %(cost)s AS unit_cost,
                      SUM(q.quantity) * %(cost)s AS value, 0 AS doc_count
                 FROM stock_quant q
                 JOIN loc l ON l.id = q.location_id
                 JOIN product_product pp ON pp.id = q.product_id
                WHERE q.quantity != 0 %(products)s
             GROUP BY l.warehouse_id, q.product_id, pp.id""",
            loc=self._isl_loc_cte(ctx), cost=self._isl_cost_sql('pp'),
            products=SQL("AND q.product_id = ANY(%s)", ctx['product_ids']) if ctx['product_ids'] is not None
            else SQL(""))


class IslInv2StockMovementListHandler(models.AbstractModel):
    """BRD report #27 Stock Movement: every receipt, delivery, internal transfer and other movement of the period,
    per warehouse and product (moves inside a warehouse included)."""
    _name = 'isl.inv2.stock.movement.list.handler'
    _inherit = ['isl.inv2.report.engine']
    _description = "Stock Movement Handler (SQL)"
    _isl_levels = [WH, PRODUCT]
    _isl_sum_labels = ['qty_in', 'qty_out']
    _isl_has_documents = True

    def _isl_grain_sql(self, ctx):
        return SQL(
            """WITH %(flows)s
               SELECT warehouse_id, product_id,
                      COALESCE(SUM(qty) FILTER (WHERE side = 0 AND date >= %(start)s), 0) AS qty_in,
                      COALESCE(-SUM(qty) FILTER (WHERE side = 1 AND date >= %(start)s), 0) AS qty_out,
                      COUNT(*) FILTER (WHERE date >= %(start)s) AS doc_count
                 FROM flows
             GROUP BY warehouse_id, product_id
               HAVING COUNT(*) FILTER (WHERE date >= %(start)s) > 0""",
            flows=self._isl_flows_cte(ctx, ctx['end']), start=ctx['start'])

    def _isl_documents_sql(self, ctx):
        return SQL(
            """WITH %(flows)s
               SELECT f.warehouse_id, f.product_id, f.date AS o_date, f.ml_id AS o_id, f.side AS o_side,
                      f.lot_key, f.location_id, f.qty, m.reference, m.picking_id, m.picking_type_id, m.is_inventory
                 FROM flows f
                 JOIN stock_move m ON m.id = f.move_id
                WHERE f.date >= %(start)s""",
            flows=self._isl_flows_cte(ctx, ctx['end']), start=ctx['start'])

    def _isl_enrich_documents(self, rows):
        rows = super()._isl_enrich_documents(rows)
        names = {loc.id: loc.display_name for loc in self.env['stock.location'].browse({r['location_id'] for r in rows})}
        for row in rows:
            row['location'] = names.get(row['location_id'], '')
            row['qty_in'] = row['qty'] if row['o_side'] == 0 else 0.0
            row['qty_out'] = -row['qty'] if row['o_side'] == 1 else 0.0
        return rows

    def _isl_document_values(self, ctx, row):
        return {'date': self._isl_local_date(row['o_date']), 'doc_type': row['doc_type'],
                'reference': row['reference'] or row['doc_type'], 'location': row['location'],
                'qty_in': row['qty_in'], 'qty_out': row['qty_out']}


class IslInv2InventoryAdjustmentHandler(models.AbstractModel):
    """BRD report #29 Inventory Adjustment History: inventory adjustments of the period per product, signed quantity
    (positive when stock comes into an internal location, negative when it leaves)."""
    _name = 'isl.inv2.inventory.adjustment.handler'
    _inherit = ['isl.inv2.report.engine']
    _description = "Inventory Adjustment History Handler (SQL)"
    _isl_levels = [PRODUCT]
    _isl_sum_labels = ['qty']
    _isl_has_documents = True

    def _isl_adjust_sql(self, ctx, select):
        product_filter = SQL("AND ml.product_id = ANY(%s)", ctx['product_ids']) if ctx['product_ids'] is not None else SQL("")
        return SQL(
            """SELECT %(select)s
                 FROM stock_move_line ml
                 JOIN stock_move m ON m.id = ml.move_id
                 JOIN stock_location src ON src.id = ml.location_id
                 JOIN stock_location dst ON dst.id = ml.location_dest_id
                WHERE m.is_inventory AND ml.state = 'done'
                  AND ml.date >= %(start)s AND ml.date <= %(end)s %(products)s""",
            select=select, start=ctx['start'], end=ctx['end'], products=product_filter)

    def _isl_grain_sql(self, ctx):
        return SQL(
            """SELECT a.product_id, SUM(a.qty) AS qty, COUNT(*) AS doc_count
                 FROM (%s) a
             GROUP BY a.product_id""",
            self._isl_adjust_sql(ctx, SQL(
                """ml.product_id,
                   CASE WHEN dst.usage = 'internal' THEN ml.quantity_product_uom ELSE -ml.quantity_product_uom END
                       ::float8 AS qty""")))

    def _isl_documents_sql(self, ctx):
        return SQL(
            """SELECT a.product_id, a.o_id, 0 AS o_side, a.o_date, a.lot_key, a.location_id, a.qty,
                      a.reference, a.picking_id, a.picking_type_id, a.is_inventory
                 FROM (%s) a""",
            self._isl_adjust_sql(ctx, SQL(
                """ml.product_id, ml.id AS o_id, ml.date AS o_date, ml.lot_id AS lot_key,
                   CASE WHEN dst.usage = 'internal' THEN dst.id ELSE src.id END AS location_id,
                   CASE WHEN dst.usage = 'internal' THEN ml.quantity_product_uom ELSE -ml.quantity_product_uom END
                       ::float8 AS qty,
                   m.reference, m.picking_id, m.picking_type_id, TRUE AS is_inventory""")))

    def _isl_enrich_documents(self, rows):
        rows = super()._isl_enrich_documents(rows)
        names = {loc.id: loc.display_name for loc in self.env['stock.location'].browse({r['location_id'] for r in rows})}
        for row in rows:
            row['location'] = names.get(row['location_id'], '')
        return rows

    def _isl_document_values(self, ctx, row):
        return {'date': self._isl_local_date(row['o_date']), 'doc_type': row['doc_type'],
                'reference': row['reference'] or row['doc_type'], 'lot': row['lot'],
                'location': row['location'], 'qty': row['qty']}
