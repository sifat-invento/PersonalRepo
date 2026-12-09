{
    'name': "ISL BIB Report Engine",
    'summary': "Shared SQL report engine of the BestinBrands BRD reports (aging-summary design)",
    'description': """
Engine used by the BestinBrands department report modules: lazy-loaded trees with an "As of" band,
unfold-all batch loading and the Options / Warehouses / Products filter bar. No reports of its own.
""",
    'version': '19.0.1.0.0',
    'category': 'Reporting',
    'author': 'Shaid Bin Md Sifat',
    'website': 'https://invento.com.bd/',
    'license': 'OEEL-1',
    'depends': ['account_reports', 'stock'],
    'installable': True,
}
