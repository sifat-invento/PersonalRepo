{
    'name': "ISL Invoice Sync (Source)",
    'summary': "Sends posted customer invoices to a target Odoo system (queue, retries, key renewal) and offers a read-only export API",
    'version': '19.0.1.14.0',
    'category': 'Accounting/Accounting',
    'author': 'Hasinur Arefin Shawon',
    'website': 'https://invento.com.bd/',
    'license': 'LGPL-3',
    'depends': ['account', 'isl_bib_sales'],
    'data': [
        'security/isl_invoice_sync_security.xml',
        'security/ir.model.access.csv',
        'data/isl_invoice_sync_cron.xml',
        'views/isl_invoice_sync_views.xml',
        'views/isl_invoice_sync_audit_views.xml',
    ],
    'installable': True,
    'application': False,
}
