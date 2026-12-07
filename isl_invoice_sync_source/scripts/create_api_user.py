"""Create or rotate the portal service user and its API key for the invoice sync export.

Run with Odoo shell (the key is written to a 0600 file, never printed):

    ISL_SYNC_KEY_FILE=~/.config/isl-invoice-sync/<db>_export_key \\
        odoo-bin shell -c <conf> -d <db> --no-http < isl_invoice_sync_source/scripts/create_api_user.py

Idempotent: reuses the user, revokes the previous key with the same description, issues a new key.
"""
import os
from datetime import datetime, timedelta

LOGIN = 'invoice_sync_export'
KEY_DESCRIPTION = 'Invoice Sync export key'
KEY_DAYS = 90

key_file = os.path.expanduser(os.environ['ISL_SYNC_KEY_FILE'])
group = env.ref('isl_invoice_sync_source.group_invoice_sync_api')
portal = env.ref('base.group_portal')

user = env['res.users'].sudo().with_context(active_test=False).search([('login', '=', LOGIN)], limit=1)
if not user:
    user = env['res.users'].sudo().create({
        'name': 'Invoice Sync Service (Export)',
        'login': LOGIN,
        'password': os.urandom(24).hex(),  # random, never used: the API key is the credential
        'group_ids': [(6, 0, [portal.id, group.id])],
    })
else:
    user.sudo().write({'group_ids': [(4, portal.id), (4, group.id)], 'active': True})

old = env['res.users.apikeys'].sudo().search([('user_id', '=', user.id), ('name', '=', KEY_DESCRIPTION)])
old.unlink()
key = env['res.users.apikeys'].with_user(user)._generate(
    'rpc', KEY_DESCRIPTION, datetime.now() + timedelta(days=KEY_DAYS))
os.makedirs(os.path.dirname(key_file), exist_ok=True)
fd = os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, 'w') as handle:
    handle.write(key)
env.cr.commit()
print(f"user {user.login} id={user.id} share={user.share} key written to {key_file} (expires in {KEY_DAYS} days)")
