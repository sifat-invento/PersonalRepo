{
    'name': "ISL BIB Purchase",
    'summary': "BestinBrands purchase order fields (BRD BIB-PUR V1.2)",
    'version': '19.0.1.7.0',
    'category': 'Inventory/Purchase',
    'author': 'Hasinur Arefin Shawon',
    'website': 'https://invento.com.bd/',
    'license': 'LGPL-3',
    'depends': ['isl_bib_contacts', 'isl_bib_inventory', 'purchase_stock'],
    'data': [
        'security/ir.model.access.csv',
        'views/purchase_order_views.xml',
        'views/isl_purchase_report_views.xml',
    ],
    'installable': True,
}
