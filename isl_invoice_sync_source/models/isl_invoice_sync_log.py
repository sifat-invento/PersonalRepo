from datetime import timedelta

from odoo import api, fields, models

DEFAULT_RETENTION_DAYS = 90


class IslInvoiceSyncLog(models.Model):
    """Attempt audit. Stores a short summary, never the full payload or personal data."""
    _name = 'isl.invoice.sync.log'
    _description = 'Invoice Sync Log'
    _order = 'timestamp desc, id desc'

    queue_id = fields.Many2one('isl.invoice.sync.queue', required=True, ondelete='cascade', index=True, readonly=True)
    timestamp = fields.Datetime(default=fields.Datetime.now, required=True, index=True, readonly=True)
    direction = fields.Selection([('request', 'Request'), ('response', 'Response')], required=True, readonly=True)
    summary = fields.Char(readonly=True)
    duration_ms = fields.Integer(readonly=True)

    @api.model
    def _sync_purge_logs(self):
        days = self.env['isl.invoice.sync.queue']._sync_param(
            'isl_invoice_sync.log_retention_days', DEFAULT_RETENTION_DAYS)
        cutoff = fields.Datetime.now() - timedelta(days=days)
        old = self.sudo().search([('timestamp', '<', cutoff)])
        old.unlink()
        return len(old)

    @api.model
    def _cron_sync_purge_logs(self):
        self._sync_purge_logs()
