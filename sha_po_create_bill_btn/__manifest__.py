{
    'name': 'PO Create Bill Button',
    'version': '1.0.0',
    'category': 'Purchase',
    'summary': "Bring back the Create Bill button in Purchase Orders alongside Upload Bill.",
    'description': """
        This module restores the **Create Bill** button while keeping Odoo’s **Upload Bill** option.
    """,
    'license': 'LGPL-3',
    'author': 'Shawon',
    'depends': ['purchase'],
    'data': [
        "views/purchase_order_view.xml",
    ],
    'installable': True,
    'auto_install': True,
}
