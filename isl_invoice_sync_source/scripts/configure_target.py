"""Store the target receiver URL, database and key on the source (Odoo shell, key never printed).

    ISL_SYNC_TARGET_URL=http://localhost:8019 ISL_SYNC_TARGET_DB=bib_25102026 \\
    ISL_SYNC_TARGET_KEY_FILE=~/.config/isl-invoice-sync/bib_25102026_receiver_key \\
        odoo-bin shell -c <conf> -d bib_new --no-http < configure_target.py
"""
import os

with open(os.path.expanduser(os.environ['ISL_SYNC_TARGET_KEY_FILE'])) as handle:
    key = handle.read().strip()
params = env['ir.config_parameter'].sudo()
params.set_param('isl_invoice_sync.target_url', os.environ['ISL_SYNC_TARGET_URL'])
params.set_param('isl_invoice_sync.target_db', os.environ['ISL_SYNC_TARGET_DB'])
params.set_param('isl_invoice_sync.target_key', key)
env.cr.commit()
print(f"target configured: {os.environ['ISL_SYNC_TARGET_URL']} db={os.environ['ISL_SYNC_TARGET_DB']} key=set ({len(key)} chars)")
