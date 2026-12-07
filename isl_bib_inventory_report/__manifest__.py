{
    'name': "ISL BIB Inventory Reports",
    'summary': "BestinBrands inventory reports in the accounting report layout (BRD BIB-INV V1.2, 5.14)",
    'version': '19.0.1.0.2',
    'category': 'Inventory/Inventory',
    'author': 'Hasinur Arefin Shawon',
    'website': 'https://invento.com.bd/',
    'license': 'OEEL-1',
    'depends': ['isl_bib_inventory', 'account_reports'],
    'data': [
        'security/ir.model.access.csv',
        'data/isl_stock_reports.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'isl_bib_inventory_report/static/src/**/*',
        ],
    },
    'installable': True,
}
