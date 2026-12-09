{
    'name': "ISL BIB Inventory Reports",
    'summary': "BestinBrands BRD Inventory reports (#1-4, 11-17, 24-29), custom ones computed in PostgreSQL",
    'description': """
Inventory section of the BRD Reports app, plus Inventory > Reporting > BIB Inventory Reports.

The ten custom inventory reports (#1-4, 11-17) run on a PostgreSQL engine:

* every figure (opening, in/out, running balances, FIFO receipts, aging buckets, dwell stays, stock value)
  is computed with aggregates and window functions instead of Python loops over all move lines;
* the report opens with its first level only; unfolding a line runs one small query limited to that line
  (warehouse / location / product) instead of reading the whole stock history again;
* "Unfold all", PDF and Excel load the whole dataset once and build the tree from it;
* partial indexes on done move lines make the source / destination location lookups index scans.

Products List by Category (#16) and Inventory Adjustment History (#29) are list views; the Odoo stock
reports (#24-28) are linked as they are. Replaces isl_bib_inventory_report and the inventory part of
isl_bib_reports.
""",
    'version': '19.0.2.1.0',
    'category': 'Inventory/Inventory',
    'author': 'Shaid Bin Md Sifat',
    'website': 'https://invento.com.bd/',
    'license': 'OEEL-1',
    'depends': ['isl_bib_inventory', 'stock_account', 'account_reports', 'isl_bib_report_engine'],
    'data': [
        'security/ir.model.access.csv',
        'data/isl_stock_reports.xml',
        'data/isl_stock_cost_reports.xml',
        'views/brd_report_menus.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'isl_bib_inventory_report_v2/static/src/**/*',
        ],
    },
    'installable': True,
}
