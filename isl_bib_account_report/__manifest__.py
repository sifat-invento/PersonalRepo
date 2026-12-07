{
    'name': "ISL BIB Accounting Reports",
    'summary': "BestinBrands BRD Accounting reports (#8, 20-22, 31-37) in the BRD Reports app",
    'description': """
Accounting section of the BRD Reports app: Department-wise Profit & Loss (ACC-BR-047) and Budget vs Actual
(ACC-FR-044) open the standard Profit and Loss with the Department analytic plan / latest budget
preselected; the Odoo financial reports (Balance Sheet, P&L, Trial Balance, ledgers, aged balances,
Cash Flow, Analytic) are linked as they are.
""",
    'version': '19.0.1.1.0',
    'category': 'Accounting/Accounting',
    'author': 'Shaid Bin Md Sifat',
    'website': 'https://invento.com.bd/',
    'license': 'OEEL-1',
    'depends': ['account_reports'],
    'data': ['views/account_report_views.xml'],
    'installable': True,
}
