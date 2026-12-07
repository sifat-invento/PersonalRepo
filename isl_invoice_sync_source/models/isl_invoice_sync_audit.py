import ipaddress
import logging
from datetime import timedelta

from werkzeug.exceptions import Forbidden, TooManyRequests

from odoo import SUPERUSER_ID, api, fields, models

_logger = logging.getLogger(__name__)

PARAM_IPS = 'isl_invoice_sync.allowed_ips'
PARAM_LIMIT = 'isl_invoice_sync.rate_limit_per_minute'
PARAM_ALERT_EMAIL = 'isl_invoice_sync.alert_email'
PARAM_ALERT_AT = 'isl_invoice_sync.alert_threshold'
DEFAULT_LIMIT = 0  # off: the pull client was never limited; set the parameter to switch it on
DEFAULT_ALERT_AT = 20
RETENTION_DAYS = 90


def parse_networks(text):
    """Comma separated addresses or CIDR ranges. Invalid entries are dropped (they never widen access)."""
    networks = []
    for item in (text or '').split(','):
        item = item.strip()
        if not item:
            continue
        try:
            networks.append(ipaddress.ip_network(item, strict=False))
        except ValueError:
            _logger.warning("Invoice sync: ignoring invalid allowlist entry %r", item)
    return networks


class IslInvoiceSyncAudit(models.Model):
    """One row per call made with the export service key: who, from where, which method, and the guard decision.
    Rows are written on their own cursor so refusals are kept even though the request is rolled back."""
    _name = 'isl.invoice.sync.audit'
    _description = 'Invoice Sync Export API Audit'
    _order = 'call_at desc, id desc'

    call_at = fields.Datetime(default=fields.Datetime.now, required=True, index=True, readonly=True)
    user_id = fields.Many2one('res.users', readonly=True, ondelete='set null')
    ip = fields.Char(readonly=True)
    endpoint = fields.Char(readonly=True)
    outcome = fields.Selection([
        ('allowed', 'Allowed'), ('denied_ip', 'Refused: IP address'), ('rate_limited', 'Refused: rate limit'),
    ], required=True, readonly=True, index=True)

    @api.model
    def _sync_guard(self, httprequest, user):
        """Raises werkzeug 403 or 429 when the call must be refused. Every decision is audited."""
        params = self.env['ir.config_parameter'].sudo()
        ip = httprequest.remote_addr or ''
        endpoint = httprequest.path.rstrip('/').rsplit('/', 1)[-1]
        networks = parse_networks(params.get_param(PARAM_IPS))
        if networks and not self._sync_ip_allowed(ip, networks):
            self._sync_audit(user, ip, endpoint, 'denied_ip')
            raise Forbidden("This address is not allowed to use the invoice sync API.")
        limit = self._sync_int(params.get_param(PARAM_LIMIT), DEFAULT_LIMIT)
        if not self._sync_audit(user, ip, endpoint, 'allowed', limit=limit):
            raise TooManyRequests("Too many requests. Retry in a minute.")

    @staticmethod
    def _sync_ip_allowed(ip, networks):
        try:
            address = ipaddress.ip_address(ip)
        except ValueError:
            return False
        return any(address in network for network in networks)

    @staticmethod
    def _sync_int(value, default):
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    def _sync_audit(self, user, ip, endpoint, outcome, limit=0):
        """Writes the row on its own cursor. With a limit, counts the calls of the last minute first and
        records 'rate_limited' instead when the limit is reached. Returns False in that case."""
        with self.env.registry.cursor() as cr:
            env = api.Environment(cr, SUPERUSER_ID, {})
            Audit = env['isl.invoice.sync.audit']
            if limit > 0 and outcome == 'allowed':
                since = fields.Datetime.now() - timedelta(minutes=1)
                recent = Audit.search_count([('user_id', '=', user.id), ('outcome', '=', 'allowed'),
                                             ('call_at', '>=', since)])
                if recent >= limit:
                    outcome = 'rate_limited'
            Audit.create({'user_id': user.id, 'ip': ip, 'endpoint': endpoint, 'outcome': outcome})
            cr.commit()
        return outcome == 'allowed'

    @api.model
    def _cron_sync_audit_purge(self):
        cutoff = fields.Datetime.now() - timedelta(days=RETENTION_DAYS)
        self.sudo().search([('call_at', '<', cutoff)]).unlink()

    @api.model
    def _cron_sync_audit_alert(self):
        """Mails the configured address when refused calls in the last hour reach the threshold."""
        params = self.env['ir.config_parameter'].sudo()
        address = params.get_param(PARAM_ALERT_EMAIL)
        if not address:
            return
        threshold = self._sync_int(params.get_param(PARAM_ALERT_AT), DEFAULT_ALERT_AT)
        since = fields.Datetime.now() - timedelta(hours=1)
        refused = self.sudo().search([('outcome', '!=', 'allowed'), ('call_at', '>=', since)])
        if len(refused) < threshold:
            return
        labels = dict(self._fields['outcome'].selection)
        counts = {}
        for row in refused:
            counts[row.outcome] = counts.get(row.outcome, 0) + 1
        lines = ''.join(f"<li>{labels[key]}: {count}</li>" for key, count in sorted(counts.items()))
        self.env['mail.mail'].sudo().create({
            'subject': f"Invoice sync export API: {len(refused)} refused calls in the last hour",
            'body_html': f"<p>Refused calls in the last hour:</p><ul>{lines}</ul>"
                         "<p>Open Invoice Sync &gt; API Audit for the addresses involved.</p>",
            'email_to': address,
            'auto_delete': True,
        }).send()
