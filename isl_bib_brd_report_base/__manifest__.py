{
    'name': "ISL BIB BRD Reports (Base)",
    'summary': "BRD Reports app shared by the BestinBrands department report modules",
    'description': """
Optional BRD Reports app: numbered shortcuts to every report of the BestinBrands BRD Report List.

The department report modules do NOT depend on this module; their reports always stay in the Reporting
menu of their own app, without numbers:

* isl_bib_inventory_report_v2: Inventory reports (#1-4, 11-17, 24-29)
* isl_bib_sales_report: Sales reports (#5-7, 18, 19, 30)
* isl_bib_purchase_report: Purchase reports (#9, 10, 23)
* isl_bib_account_report: Accounting reports (#8, 20-22, 31-37)

This module adds the numbered menus for the department modules installed, and keeps them in sync each
time a module is installed or uninstalled. Uninstalling it removes only the BRD Reports app.
""",
    'version': '19.0.2.0.0',
    'category': 'Reporting',
    'author': 'Shaid Bin Md Sifat',
    'website': 'https://invento.com.bd/',
    'license': 'OEEL-1',
    'depends': ['web'],
    'data': [
        'views/brd_reports_menu.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'isl_bib_brd_report_base/static/src/**/*',
        ],
    },
    'installable': True,
}
