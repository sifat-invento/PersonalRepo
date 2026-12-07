"""Export service user and key names no longer name a specific server. User id and keys are unchanged."""

RENAMES = [
    ("UPDATE res_users SET login = 'invoice_sync_export' "
     "WHERE login = 'sync_api_bibdev' "
     "AND NOT EXISTS (SELECT 1 FROM res_users WHERE login = 'invoice_sync_export')"),
    ("UPDATE res_partner SET name = 'Invoice Sync Service (Export)' "
     "WHERE id IN (SELECT partner_id FROM res_users WHERE login = 'invoice_sync_export') "
     "AND name = 'bibdev Integration (API)'"),
    ("UPDATE res_users_apikeys SET name = 'Invoice Sync export key' "
     "WHERE name = 'bibdev invoice export (portal service)'"),
]


def migrate(cr, version):
    for query in RENAMES:
        cr.execute(query)
