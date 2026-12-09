{
    'name': "ISL BIB Purchase Reports",
    'summary': "BestinBrands BRD Purchase reports (#9, 10, 23) in the BRD Reports app",
    'description': """
Purchase section of the BRD Reports app: Product Purchase Details and SKU Purchase Price History
(isl_bib_purchase), Periodical Purchase Comparison (YoY / MoM pivot) and Purchase Analysis.
""",
    'version': '19.0.2.0.0',
    'category': 'Inventory/Purchase',
    'author': 'Shaid Bin Md Sifat',
    'website': 'https://invento.com.bd/',
    'license': 'OEEL-1',
    'depends': ['isl_bib_purchase', 'isl_bib_report_engine'],
    'data': [
        'data/purchase_reports.xml',
        'views/purchase_report_views.xml',
        'views/purchase_menus.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'isl_bib_purchase_report/static/src/components/*.xml',
        ],
    },
    'installable': True,
}
