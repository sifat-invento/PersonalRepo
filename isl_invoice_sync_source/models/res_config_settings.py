from datetime import datetime

from odoo import api, fields, models
from odoo.exceptions import UserError

from .isl_invoice_sync_queue import (
    PARAM_KEY_EXPIRES, PARAM_TARGET_DB, PARAM_TARGET_KEY, PARAM_TARGET_URL, IslSyncTransportError, sync_url_problem)

KEYS = {
    'isl_sync_enabled': 'isl_invoice_sync.enabled',
    'isl_sync_batch_size': 'isl_invoice_sync.batch_size',
    'isl_sync_max_attempts': 'isl_invoice_sync.max_attempts',
    'isl_sync_log_retention_days': 'isl_invoice_sync.log_retention_days',
}


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    isl_sync_enabled = fields.Boolean(string="Invoice sync enabled")
    isl_sync_batch_size = fields.Integer(string="Invoices per run", default=20)
    isl_sync_max_attempts = fields.Integer(string="Max attempts before failed", default=8)
    isl_sync_log_retention_days = fields.Integer(string="Keep sync logs (days)", default=90)
    isl_sync_target_url = fields.Char(string="Target address", groups='base.group_system')
    isl_sync_target_db = fields.Char(string="Target database", groups='base.group_system')
    isl_sync_target_key = fields.Char(string="Target key", groups='base.group_system')
    isl_sync_key_expires = fields.Char(string="Key expires", readonly=True, groups='base.group_system')

    @api.model
    def get_values(self):
        res = super().get_values()
        params = self.env['ir.config_parameter'].sudo()
        expiry = params.get_param(PARAM_KEY_EXPIRES)
        res.update(
            isl_sync_enabled=str(params.get_param(KEYS['isl_sync_enabled'], 'False')).lower() in ('true', '1'),
            isl_sync_batch_size=int(params.get_param(KEYS['isl_sync_batch_size'], 20)),
            isl_sync_max_attempts=int(params.get_param(KEYS['isl_sync_max_attempts'], 8)),
            isl_sync_log_retention_days=int(params.get_param(KEYS['isl_sync_log_retention_days'], 90)),
            isl_sync_target_url=params.get_param(PARAM_TARGET_URL) or False,
            isl_sync_target_db=params.get_param(PARAM_TARGET_DB) or False,
            isl_sync_target_key=params.get_param(PARAM_TARGET_KEY) or False,
            isl_sync_key_expires=self._isl_sync_expiry_label(expiry),
        )
        return res

    @api.model
    def _isl_sync_expiry_label(self, expiry):
        if not expiry:
            return self.env._("Unknown — click Test connection")
        days = (fields.Datetime.to_datetime(expiry) - datetime.now()).days
        return self.env._("%(date)s (in %(days)s days, renewed automatically 15 days before)",
                          date=expiry[:10], days=days)

    def set_values(self):
        super().set_values()
        params = self.env['ir.config_parameter'].sudo()
        params.set_param(KEYS['isl_sync_enabled'], str(bool(self.isl_sync_enabled)))
        params.set_param(KEYS['isl_sync_batch_size'], str(self.isl_sync_batch_size))
        params.set_param(KEYS['isl_sync_max_attempts'], str(self.isl_sync_max_attempts))
        params.set_param(KEYS['isl_sync_log_retention_days'], str(self.isl_sync_log_retention_days))
        url = (self.isl_sync_target_url or '').strip().rstrip('/') or False
        if url and sync_url_problem(url):
            raise UserError(self.env._("The target address must start with https:// "
                                       "(plain http:// is allowed only for localhost)."))
        params.set_param(PARAM_TARGET_URL, url)
        params.set_param(PARAM_TARGET_DB, (self.isl_sync_target_db or '').strip() or False)
        key = (self.isl_sync_target_key or '').strip() or False
        if key != (params.get_param(PARAM_TARGET_KEY) or False):
            params.set_param(PARAM_TARGET_KEY, key)
            params.set_param(PARAM_KEY_EXPIRES, False)  # expiry of a pasted key is learned by the next ping

    def action_isl_sync_test_connection(self):
        self.set_values()
        try:
            body = self.env['isl.invoice.sync.queue']._sync_ping()
        except IslSyncTransportError as error:
            return self._isl_sync_notify('danger', self.env._("Connection failed: %s", error))
        return self._isl_sync_notify('success', self.env._(
            "Connected to the target system as %(user)s. Key expires %(expiry)s.",
            user=body.get('user') or '?', expiry=(body.get('key_expires_at') or '?')[:10]))

    def action_isl_sync_renew_key(self):
        self.set_values()
        try:
            body = self.env['isl.invoice.sync.queue']._sync_rotate_key()
        except IslSyncTransportError as error:
            return self._isl_sync_notify('danger', self.env._("Key renewal failed: %s", error))
        return self._isl_sync_notify('success', self.env._(
            "New target key stored. It expires %s.", (body.get('expires_at') or '?')[:10]))

    @staticmethod
    def _isl_sync_notify(kind, message):
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {'type': kind, 'message': message, 'sticky': kind == 'danger'},
        }
