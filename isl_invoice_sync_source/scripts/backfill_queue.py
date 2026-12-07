"""Queue posted customer invoices that were posted before the outbox existed (approved as O6).
Safe to re-run: already queued invoices are skipped.

    odoo-bin shell -c <conf> -d bib_new --no-http < backfill_queue.py
"""
moves = env['account.move'].sudo().search([('move_type', '=', 'out_invoice'), ('state', '=', 'posted')])
created = env['isl.invoice.sync.queue']._sync_enqueue(moves)
env.cr.commit()
print(f"posted customer invoices: {len(moves)}; newly queued: {len(created)}")
