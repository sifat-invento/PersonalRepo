import hashlib
import hmac
import json
import logging
import time
from datetime import timedelta
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from odoo import api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

PARAM_ENABLED = 'isl_invoice_sync.enabled'
PARAM_BATCH_SIZE = 'isl_invoice_sync.batch_size'
PARAM_MAX_ATTEMPTS = 'isl_invoice_sync.max_attempts'
DEFAULT_BATCH_SIZE = 20
DEFAULT_MAX_ATTEMPTS = 8
BACKOFF_CAP_MINUTES = 360
STUCK_AFTER = timedelta(minutes=15)
PARAM_TARGET_URL = 'isl_invoice_sync.target_url'
PARAM_TARGET_DB = 'isl_invoice_sync.target_db'
PARAM_TARGET_KEY = 'isl_invoice_sync.target_key'
PARAM_KEY_EXPIRES = 'isl_invoice_sync.target_key_expires'
PARAM_HMAC_SECRET = 'isl_invoice_sync.hmac_secret'
ROTATE_BEFORE_DAYS = 15
WARN_BEFORE_DAYS = 7
LOCAL_HOSTS = ('localhost', '127.0.0.1', '::1')


def sync_url_problem(url):
    """None when the target address may carry the key; otherwise the reason. Plain HTTP only for this machine."""
    parts = urlsplit(url or '')
    if parts.scheme == 'https' and parts.hostname:
        return None
    if parts.scheme == 'http' and parts.hostname in LOCAL_HOSTS:
        return None
    return "The target address must start with https:// (plain http:// is allowed only for localhost)."


class IslSyncTransportError(Exception):
    """Raised by the transport. retryable=True for network, timeout and 5xx; False for a rejected payload."""

    def __init__(self, message, retryable=True):
        super().__init__(message)
        self.retryable = retryable


class IslInvoiceSyncQueue(models.Model):
    """Outbox: one row per posted customer invoice. Written in the same transaction as the post."""
    _name = 'isl.invoice.sync.queue'
    _description = 'Invoice Sync Queue'
    _order = 'id desc'

    _unique_move = models.Constraint('UNIQUE(move_id)', 'An invoice is queued for sync only once.')

    move_id = fields.Many2one('account.move', required=True, ondelete='cascade', index=True, readonly=True)
    move_name = fields.Char(related='move_id.name', store=True, readonly=True, string='Invoice')
    company_id = fields.Many2one(related='move_id.company_id', store=True, readonly=True)
    state = fields.Selection([
        ('pending', 'Pending'), ('sending', 'Sending'), ('retry', 'Retry'),
        ('done', 'Done'), ('failed', 'Failed'),
    ], default='pending', required=True, index=True, readonly=True)
    attempt_count = fields.Integer(readonly=True)
    next_attempt_at = fields.Datetime(index=True, readonly=True)
    last_sent_at = fields.Datetime(readonly=True)
    last_error = fields.Char(readonly=True)
    target_invoice_id = fields.Integer(readonly=True)
    target_invoice_name = fields.Char(readonly=True)
    log_ids = fields.One2many('isl.invoice.sync.log', 'queue_id', string='Attempts', readonly=True)

    # ---- enqueue (called from the post hook on account.move) -----------------------------------

    @api.model
    def _sync_enqueue(self, moves):
        candidates = moves.filtered(lambda m: m.move_type == 'out_invoice' and m.state == 'posted')
        already = self.sudo().search([('move_id', 'in', candidates.ids)]).move_id
        new = candidates - already
        return self.sudo().create([{
            'move_id': move.id,
            'state': 'pending',
            'next_attempt_at': fields.Datetime.now(),
        } for move in new])

    # ---- payload (fixed mapping, see architecture plan section 6.1) -----------------------------

    def _sync_push_payload(self):
        self.ensure_one()
        move = self.move_id
        invoice_partner = move.partner_id
        # Customer master data comes from the commercial partner, so a billing contact of a customer
        # uses the customer's code and groups.
        customer = invoice_partner.commercial_partner_id
        # Sale Order number(s) and Customer PO Reference come from the invoiced sale orders, never from the
        # invoice's own reference (that holds the order name when the order has no Customer PO)
        orders = move.invoice_line_ids.sale_line_ids.order_id
        # Amounts travel in the company currency (signed fields are always company currency and positive for a
        # customer invoice). The original invoice currency and total go along for the note on the target.
        return {
            'requisition_no': move.name,
            # BIBAR matches its Customer ID on the Legacy Customer Code; the Customer Code is the fallback.
            'customer_id': (customer.isl_legacy_customer_code or '').strip() or customer.isl_customer_code or False,
            'customer_name': customer.name or False,
            'customer_email': customer.email or False,
            'customer_phone': customer.phone or False,
            'total_accepted_amount': move.amount_untaxed_signed,
            'total_tax': move.amount_tax_signed,
            'currency': move.company_id.currency_id.name,
            'invoice_currency': move.currency_id.name,
            'invoice_amount_total': move.amount_total,
            'invoice_date': move.invoice_date.isoformat() if move.invoice_date else False,
            # The posted invoice's payment term is final; the target matches it by name (none: customer's term)
            'payment_term': move.invoice_payment_term_id.name or False,
            'partner_group': customer.isl_partner_group_id.name or False,
            'customer_group': customer.isl_customer_group_id.name or False,
            'department': customer.isl_customer_department_id.name or False,
            'sale_order': ', '.join(sorted(set(orders.mapped('name')))) or False,
            'customer_po': ', '.join(sorted({ref for ref in orders.mapped('client_order_ref') if ref})) or False,
            # Customer flags, copied from the Partner Group on the customer (always sent, true or false)
            'track_bill_submission': bool(customer.isl_track_bill_submission),
            'track_blocked': bool(customer.isl_track_blocked),
            # Company or person, the address (codes for state and country) and the active child contacts
            'customer_is_company': bool(customer.is_company),
            'customer_street': customer.street or False,
            'customer_street2': customer.street2 or False,
            'customer_city': customer.city or False,
            'customer_zip': customer.zip or False,
            'customer_state': customer.state_id.code or False,
            'customer_country': customer.country_id.code or False,
            'customer_contacts': self._sync_contact_payloads(customer),
        }

    def _sync_contact_payloads(self, customer):
        """Active child contacts of the customer (people, invoice and delivery addresses), oldest first."""
        return [{
            'ref': str(child.id),
            'name': child.name or False,
            'type': child.type or 'contact',
            'function': child.function or False,
            'email': child.email or False,
            'phone': child.phone or False,
            'is_company': bool(child.is_company),
            'street': child.street or False,
            'street2': child.street2 or False,
            'city': child.city or False,
            'zip': child.zip or False,
            'state': child.state_id.code or False,
            'country': child.country_id.code or False,
        } for child in customer.child_ids.sorted('id')]

    # ---- settings -------------------------------------------------------------------------------

    @api.model
    def _sync_param(self, key, default):
        value = self.env['ir.config_parameter'].sudo().get_param(key)
        try:
            return int(value) if value not in (None, False, '') else default
        except ValueError:
            return default

    @api.model
    def _sync_enabled(self):
        value = self.env['ir.config_parameter'].sudo().get_param(PARAM_ENABLED)
        return str(value).lower() in ('true', '1')

    # ---- retry policy ---------------------------------------------------------------------------

    @api.model
    def _sync_backoff_minutes(self, attempt):
        return min(2 ** attempt, BACKOFF_CAP_MINUTES)

    # ---- worker ---------------------------------------------------------------------------------

    @api.model
    def _sync_recover_stuck(self):
        """A worker that died mid-send leaves rows in 'sending'. Return them to retry after 15 minutes."""
        stuck = self.sudo().search([
            ('state', '=', 'sending'),
            ('last_sent_at', '<', fields.Datetime.now() - STUCK_AFTER),
        ])
        stuck.write({'state': 'retry', 'next_attempt_at': fields.Datetime.now()})
        return len(stuck)

    @api.model
    def _sync_claim_sql(self):
        # Only rows still waiting are claimed: a row another worker finished between search and claim is skipped
        return ("SELECT id FROM isl_invoice_sync_queue WHERE id IN %s "
                "AND state IN ('pending', 'retry') FOR UPDATE SKIP LOCKED")

    @api.model
    def _sync_run_batch(self, transport=None, commit=False):
        transport = transport or self._sync_transport_default
        batch_size = self._sync_param(PARAM_BATCH_SIZE, DEFAULT_BATCH_SIZE)
        now = fields.Datetime.now()
        due = self.sudo().search([
            ('state', 'in', ('pending', 'retry')),
            '|', ('next_attempt_at', '=', False), ('next_attempt_at', '<=', now),
        ], order='next_attempt_at asc, id asc', limit=batch_size)
        if not due:
            return 0
        # Claim the rows; rows another worker holds are skipped, never waited for
        self.env.cr.execute(self._sync_claim_sql(), [tuple(due.ids)])
        claimed = self.sudo().browse([row[0] for row in self.env.cr.fetchall()])
        claimed.write({'state': 'sending', 'last_sent_at': now})
        if commit:
            self.env.cr.commit()
        for queue in claimed:
            try:
                with self.env.cr.savepoint():
                    queue._sync_send_one(transport)
            except Exception as error:
                # Any unexpected error counts as a failed attempt; it must never leave the row in 'sending'
                _logger.exception('Invoice sync crashed on %s', queue.move_name)
                queue.invalidate_recordset()
                queue._sync_log('response', summary=f"crash: {error}")
                queue._sync_failed(queue.attempt_count + 1, f"Unexpected error: {error}", retryable=True)
            if commit:
                self.env.cr.commit()
        return len(claimed)

    def _sync_send_one(self, transport):
        self.ensure_one()
        attempt = self.attempt_count + 1
        move = self.move_id
        if move.state != 'posted' or move.move_type != 'out_invoice':
            # Cancelled or reset invoices must never reach the target
            self._sync_failed(attempt, "Invoice is no longer posted; not sent.", retryable=False)
            return
        payload = self._sync_push_payload()
        self._sync_log('request', summary=f"POST {payload['requisition_no']} attempt {attempt}")
        started = time.monotonic()
        try:
            result = transport(payload)
        except IslSyncTransportError as error:
            duration = int((time.monotonic() - started) * 1000)
            self._sync_log('response', summary=f"error: {error}", duration_ms=duration)
            self._sync_failed(attempt, str(error), retryable=error.retryable)
            return
        duration = int((time.monotonic() - started) * 1000)
        status = result.get('status')
        self._sync_log('response', summary=f"status {status}", duration_ms=duration)
        if status in ('created', 'skipped'):
            self.write({
                'state': 'done',
                'attempt_count': attempt,
                'next_attempt_at': False,
                'last_error': False,
                'target_invoice_id': result.get('target_id') or False,
                'target_invoice_name': result.get('target_name') or False,
            })
        else:
            self._sync_failed(attempt, result.get('message') or 'rejected by target', retryable=False)

    def _sync_failed(self, attempt, message, retryable):
        max_attempts = self._sync_param(PARAM_MAX_ATTEMPTS, DEFAULT_MAX_ATTEMPTS)
        if retryable and attempt < max_attempts:
            self.write({
                'state': 'retry',
                'attempt_count': attempt,
                'last_error': message[:255],
                'next_attempt_at': fields.Datetime.now() + timedelta(minutes=self._sync_backoff_minutes(attempt)),
            })
        else:
            self.write({
                'state': 'failed',
                'attempt_count': attempt,
                'last_error': message[:255],
                'next_attempt_at': False,
            })

    def _sync_log(self, direction, summary, duration_ms=0):
        for queue in self:
            self.env['isl.invoice.sync.log'].sudo().create({
                'queue_id': queue.id,
                'direction': direction,
                'summary': summary[:255],
                'duration_ms': duration_ms,
            })

    @api.model
    def _sync_transport_default(self, payload):
        """JSON-2 call to the target receiver. Maps each HTTP outcome to a queue decision."""
        status, body = self._sync_target_post('receive', payload)
        if status == 200 and isinstance(body, dict) and body.get('status') in ('created', 'skipped'):
            return body
        self._sync_raise_for_status(status, body)

    @api.model
    def _sync_target_post(self, method, payload, timeout=30):
        """POST to /json/2/bib.invoice.sync.receiver/<method> with the stored address, database and key.
        Returns (status, body). Missing configuration, network failures and unreadable replies raise retryable."""
        params = self.env['ir.config_parameter'].sudo()
        base_url = (params.get_param(PARAM_TARGET_URL) or '').rstrip('/')
        target_db = params.get_param(PARAM_TARGET_DB) or ''
        key = params.get_param(PARAM_TARGET_KEY) or ''
        if not (base_url and target_db and key):
            raise IslSyncTransportError("Target is not configured (url, database or key missing).", retryable=True)
        problem = sync_url_problem(base_url)
        if problem:  # never send the key over an unencrypted connection; retried once the address is fixed
            raise IslSyncTransportError(problem, retryable=True)
        headers = {
            'Authorization': f'bearer {key}',
            'X-Odoo-Database': target_db,
            'Content-Type': 'application/json',
        }
        url = f"{base_url}/json/2/bib.invoice.sync.receiver/{method}"
        try:
            return self._sync_http_post(url, payload, headers, timeout=timeout)
        except (URLError, TimeoutError, OSError) as error:
            raise IslSyncTransportError(f"Target unreachable: {error}", retryable=True) from None
        except ValueError as error:
            raise IslSyncTransportError(f"Target sent an invalid response: {error}", retryable=True) from None

    @api.model
    def _sync_raise_for_status(self, status, body):
        message = (body.get('message') if isinstance(body, dict) else None) or f"HTTP {status}"
        if status >= 500 or status == 429:
            raise IslSyncTransportError(f"Target busy ({status}): {message}", retryable=True)
        if status == 403:
            # The target refused this sender (address allowlist or signature): a setup problem that is fixed
            # on the target, not a bad invoice, so the invoice stays queued and is retried.
            raise IslSyncTransportError(f"Target refused this sender ({status}): {message}", retryable=True)
        raise IslSyncTransportError(f"Target rejected ({status}): {message}", retryable=False)

    # ---- service key: connection test and automatic renewal ------------------------------------

    @api.model
    def _sync_ping(self):
        """Connection test; also records when the target key expires."""
        status, body = self._sync_target_post('ping', {}, timeout=15)
        if status == 200 and isinstance(body, dict) and body.get('status') == 'ok':
            self.env['ir.config_parameter'].sudo().set_param(PARAM_KEY_EXPIRES, body.get('key_expires_at') or False)
            return body
        self._sync_raise_for_status(status, body)

    @api.model
    def _sync_rotate_key(self):
        """Ask the target for a fresh key with the current one, and store it. The old key stays valid on the target
        until it expires, so a failure between the two steps never stops the sync."""
        status, body = self._sync_target_post('rotate_key', {}, timeout=30)
        if not (status == 200 and isinstance(body, dict) and body.get('key')):
            self._sync_raise_for_status(status, body)
        params = self.env['ir.config_parameter'].sudo()
        params.set_param(PARAM_TARGET_KEY, body['key'])
        params.set_param(PARAM_KEY_EXPIRES, body.get('expires_at') or False)
        return body

    @api.model
    def _sync_key_expiry(self):
        value = self.env['ir.config_parameter'].sudo().get_param(PARAM_KEY_EXPIRES)
        return fields.Datetime.to_datetime(value) if value else False

    @api.model
    def _sync_target_configured(self):
        params = self.env['ir.config_parameter'].sudo()
        return all(params.get_param(key) for key in (PARAM_TARGET_URL, PARAM_TARGET_DB, PARAM_TARGET_KEY))

    @api.model
    def _cron_sync_rotate_key(self, commit=True):
        """Daily: renew the target key ROTATE_BEFORE_DAYS before it expires. Warns the accounting managers when
        renewal fails and the key is about to expire (or is already refused), so nobody has to remember."""
        if not self._sync_target_configured():
            return
        now = fields.Datetime.now()
        try:
            if not self._sync_key_expiry():
                self._sync_ping()
            expiry = self._sync_key_expiry()
            if expiry and expiry - now <= timedelta(days=ROTATE_BEFORE_DAYS):
                self._sync_rotate_key()
                if commit:  # the new key must be kept even if a later step of this run fails
                    self.env.cr.commit()
                _logger.info("Invoice sync: target key renewed, new key expires %s", self._sync_key_expiry())
        except IslSyncTransportError as error:
            expiry = self._sync_key_expiry()
            _logger.warning("Invoice sync: target key renewal failed: %s", error)
            if not error.retryable or not expiry or expiry - now <= timedelta(days=WARN_BEFORE_DAYS):
                self._sync_notify_managers(
                    self.env._("Invoice Sync key renewal failed"),
                    self.env._("The target key could not be renewed: %(error)s. Key expiry: %(expiry)s. "
                               "Generate a new key on the target system (Invoice Sync ▸ Configuration ▸ Service Key) "
                               "and paste it in Accounting ▸ Configuration ▸ Settings ▸ Invoice Sync.",
                               error=str(error), expiry=expiry or self.env._("unknown")))

    @api.model
    def _sync_notify_managers(self, subject, body):
        group = self.env.ref('account.group_account_manager')
        managers = self.env['res.users'].sudo().search([('all_group_ids', 'in', group.id), ('share', '=', False)])
        if managers:
            self.env['mail.thread'].sudo().message_notify(
                partner_ids=managers.partner_id.ids, subject=subject, body=body)

    @api.model
    def _sync_http_post(self, url, payload, headers, timeout=30):
        """Returns (status, decoded JSON body). HTTP errors are returned, not raised; network errors raise."""
        data = json.dumps(payload).encode()
        headers = dict(headers, **self._sync_signature_headers(urlsplit(url).path, data))
        request = Request(url, data=data, headers=headers, method='POST')
        try:
            with urlopen(request, timeout=timeout) as response:
                return response.status, json.loads(response.read() or b'null')
        except HTTPError as error:
            raw = error.read() or b''
            try:
                body = json.loads(raw)
            except ValueError:
                body = {'message': raw[:200].decode(errors='replace')}
            return error.code, body

    @api.model
    def _sync_signature_headers(self, path, data):
        """HMAC-SHA256 over '<timestamp>.<path>.<exact body>' (the path binds a signature to one method) with the secret shared with the target. Empty when no secret
        is stored, so the push keeps working against a target that does not check signatures yet."""
        secret = self.env['ir.config_parameter'].sudo().get_param(PARAM_HMAC_SECRET)
        if not secret:
            return {}
        stamp = str(int(time.time()))
        digest = hmac.new(secret.encode(), stamp.encode() + b'.' + path.encode() + b'.' + data, hashlib.sha256).hexdigest()
        return {'X-Sync-Timestamp': stamp, 'X-Sync-Signature': digest}

    # ---- actions --------------------------------------------------------------------------------

    def action_requeue(self):
        for queue in self:
            if queue.state != 'failed':
                raise UserError(self.env._("Only failed rows can be sent again."))
        self.write({
            'state': 'pending',
            'attempt_count': 0,
            'last_error': False,
            'next_attempt_at': fields.Datetime.now(),
        })

    # ---- cron entry points ----------------------------------------------------------------------

    @api.model
    def _cron_sync_run(self):
        if not self._sync_enabled():
            return
        self._sync_recover_stuck()
        self.env.cr.commit()
        self._sync_run_batch(commit=True)
