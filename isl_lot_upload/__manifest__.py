{
    'name': 'ISL Lot Upload',
    'version': '19.0.1.5.1',
    'summary': 'Import lot numbers onto receipts and deliveries from Excel/CSV, with preview, dashboard and labels',
    'description': """
Import the lots of a lot-tracked, saleable Goods product onto a receipt or a
delivery that is Waiting or Ready, from the line's Detailed Operations.
Each file row (Lot, Qty) is checked - against the lot's free stock on a
delivery, and against the line's demand always - previewed, and only the valid
rows are applied. Manufacturing Date and Expiry Date columns fill the same
fields as Detailed Operations (new lots on a receipt; existing lots keep
theirs). Every upload is kept with its accepted and rejected rows, and labels
can be printed for the uploaded lots.
""",
    'category': 'Inventory',
    'author': 'ISL Dev team- Hasinur Arefin Shawon, Shaid Bin MD Sifat',
    'website': 'https://invento.com.bd/',
    'license': 'LGPL-3',
    'depends': ['stock', 'mail', 'isl_bib_inventory'],
    'external_dependencies': {'python': ['openpyxl', 'xlsxwriter']},
    'data': [
        'security/ir.model.access.csv',
        'data/sequence.xml',
        'report/lot_upload_label_report.xml',
        'views/lot_upload_views.xml',
        'views/stock_picking_views.xml',
    ],
    'installable': True,
    'auto_install': False,
}
