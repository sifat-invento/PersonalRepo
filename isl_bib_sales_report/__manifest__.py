{
    'name': "ISL BIB Sales Reports",
    'summary': "BestinBrands BRD Sales reports (#5-7, 18, 19, 30) in the BRD Reports app",
    'description': """
Sales section of the BRD Reports app: Customer Gross to Net, Customer / Product Net Sales Margin and
Product Sales Details (isl_bib_sales analysis), Periodical Sales Comparison (YoY / MoM pivot) and Sales Analysis.
""",
    'version': '19.0.2.0.0',
    'category': 'Sales/Sales',
    'author': 'Shaid Bin Md Sifat',
    'website': 'https://invento.com.bd/',
    'license': 'OEEL-1',
    'depends': ['isl_bib_sales', 'isl_bib_report_engine'],
    'data': [
        'data/sales_reports.xml',
        'views/sales_report_views.xml',
        'views/sales_menus.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'isl_bib_sales_report/static/src/components/*.xml',
        ],
    },
    'installable': True,
}
