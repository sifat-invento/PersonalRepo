from odoo import SUPERUSER_ID, api

# Records removed from the security files are not deleted by an upgrade: remove them here.
REMOVED_ACCESS = [
    'access_account_move_invoice_sync_api', 'access_res_partner_invoice_sync_api',
    'access_res_currency_invoice_sync_api', 'access_isl_partner_group_invoice_sync_api',
    'access_isl_customer_group_invoice_sync_api', 'access_hr_department_invoice_sync_api',
    'rule_account_move_invoice_sync_api', 'rule_res_partner_invoice_sync_api',
]


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    for name in REMOVED_ACCESS:
        record = env.ref('isl_invoice_sync_source.' + name, raise_if_not_found=False)
        if record:
            record.unlink()
