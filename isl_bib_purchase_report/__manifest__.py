{
    'name': "ISL BIB Purchase Reports",
    'summary': "BestinBrands BRD Purchase reports (#9, 10, 23) in the BRD Reports app",
    'description': """
Purchase section of the BRD Reports app: Product Purchase Details and SKU Purchase Price History
(isl_bib_purchase), Periodical Purchase Comparison (YoY / MoM pivot) and Purchase Analysis.
""",
    'version': '19.0.1.1.0',
    'category': 'Inventory/Purchase',
    'author': 'Shaid Bin Md Sifat',
    'website': 'https://invento.com.bd/',
    'license': 'OEEL-1',
    'depends': ['isl_bib_purchase'],
    'data': ['views/purchase_report_views.xml'],
    'installable': True,
}
