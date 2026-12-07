import hashlib
import hmac
import json
import os
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from odoo.addons.isl_invoice_sync_source.models.isl_invoice_sync_queue import IslSyncTransportError

from .common import SyncExportCommon

EXPORT = '/json/2/isl.invoice.sync.source/export_posted_invoices'
PARAM_IPS = 'isl_invoice_sync.allowed_ips'
PARAM_LIMIT = 'isl_invoice_sync.rate_limit_per_minute'
PARAM_SECRET = 'isl_invoice_sync.hmac_secret'
PARAM_ALERT_EMAIL = 'isl_invoice_sync.alert_email'
PARAM_ALERT_AT = 'isl_invoice_sync.alert_threshold'
QUEUE_MODULE = 'odoo.addons.isl_invoice_sync_source.models.isl_invoice_sync_queue'


@tagged('post_install', '-at_install', 'bib', 'bib_e2e')
class TestExportApiGuard(SyncExportCommon, HttpCase):
    """Guard on the export service key: IP allowlist, rate limit, audit. Tests run from 127.0.0.1."""

    def setUp(self):
        super().setUp()
        self.params = self.env['ir.config_parameter'].sudo()
        self.api_user = self.env['res.users'].create({
            'name': 'Guard Export Service', 'login': 'guard_export_service',
            'group_ids': [(6, 0, [self.env.ref('base.group_portal').id,
                                  self.env.ref('isl_invoice_sync_source.group_invoice_sync_api').id])],
        })
        self.key = self.env['res.users.apikeys'].with_user(self.api_user)._generate(
            'rpc', 'guard test', datetime.now() + timedelta(days=1))
        self.Audit = self.env['isl.invoice.sync.audit'].sudo()

    def _post(self, body=None):
        headers = {'Authorization': f'bearer {self.key}', 'X-Odoo-Database': self.env.cr.dbname,
                   'Content-Type': 'application/json'}
        return self.url_open(EXPORT, data=json.dumps(body or {'limit': 1}).encode(), headers=headers)

    def _rows(self, outcome):
        self.env.cr.flush()
        return self.Audit.search([('user_id', '=', self.api_user.id), ('outcome', '=', outcome)])

    def test_defaults_let_the_call_through_and_record_an_audit_row(self):
        self.assertEqual(self._post().status_code, 200)
        row = self._rows('allowed')
        self.assertEqual((len(row), row.endpoint, row.ip), (1, 'export_posted_invoices', '127.0.0.1'))

    def test_no_rate_limit_applies_until_one_is_configured(self):
        self.assertTrue(all(self._post().status_code == 200 for _ in range(70)))

    @mute_logger('odoo.http')
    def test_ip_outside_the_allowlist_gets_403(self):
        self.params.set_param(PARAM_IPS, '203.0.113.7, 198.51.100.0/24')
        self.assertEqual(self._post().status_code, 403)

    def test_ip_inside_the_allowlist_passes(self):
        self.params.set_param(PARAM_IPS, '10.0.0.1, 127.0.0.0/8')
        self.assertEqual(self._post().status_code, 200)

    @mute_logger('odoo.http')
    def test_malformed_allowlist_entry_does_not_open_the_door(self):
        self.params.set_param(PARAM_IPS, 'not-an-ip, 203.0.113.7')
        self.assertEqual(self._post().status_code, 403)

    @mute_logger('odoo.http')
    def test_calls_over_the_limit_get_429(self):
        self.params.set_param(PARAM_LIMIT, '2')
        self.assertEqual([self._post().status_code for _ in range(4)], [200, 200, 429, 429])

    def test_limit_zero_switches_the_limiter_off(self):
        self.params.set_param(PARAM_LIMIT, '0')
        self.assertTrue(all(self._post().status_code == 200 for _ in range(4)))

    @mute_logger('odoo.http')
    def test_the_export_key_cannot_read_other_models(self):
        headers = {'Authorization': f'bearer {self.key}', 'X-Odoo-Database': self.env.cr.dbname,
                   'Content-Type': 'application/json'}
        for model in ('account.move', 'res.users', 'res.users.apikeys', 'ir.config_parameter', 'ir.attachment',
                      'isl.invoice.sync.queue', 'isl.invoice.sync.audit', 'res.partner.bank'):
            with self.subTest(model=model):
                response = self.url_open(f'/json/2/{model}/search_read', headers=headers,
                                         data=json.dumps({'domain': [], 'fields': ['id'], 'limit': 1}).encode())
                self.assertIn(response.status_code, (403, 404))

    def test_purge_removes_old_rows_only(self):
        from odoo import fields
        old = fields.Datetime.now() - timedelta(days=120)
        stale = self.Audit.create({'user_id': self.api_user.id, 'outcome': 'allowed', 'endpoint': 'x', 'ip': '1.1.1.1',
                                   'call_at': old})
        fresh = self.Audit.create({'user_id': self.api_user.id, 'outcome': 'allowed', 'endpoint': 'x', 'ip': '1.1.1.1'})
        self.Audit._cron_sync_audit_purge()
        self.assertFalse(stale.exists())
        self.assertTrue(fresh.exists())

    def test_alert_mails_the_address_when_refusals_pass_the_threshold(self):
        self.params.set_param(PARAM_ALERT_EMAIL, 'security@example.com')
        self.params.set_param(PARAM_ALERT_AT, '2')
        for _ in range(2):
            self.Audit.create({'user_id': self.api_user.id, 'outcome': 'denied_ip', 'endpoint': 'x', 'ip': '203.0.113.9'})
        Mail = self.env['mail.mail'].sudo()
        before = Mail.search_count([('email_to', '=', 'security@example.com')])
        self.Audit._cron_sync_audit_alert()
        self.assertEqual(Mail.search_count([('email_to', '=', 'security@example.com')]), before + 1)

    def test_alert_without_an_address_does_not_raise(self):
        self.params.set_param(PARAM_ALERT_AT, '1')
        self.Audit.create({'user_id': self.api_user.id, 'outcome': 'denied_ip', 'endpoint': 'x', 'ip': '203.0.113.9'})
        self.Audit._cron_sync_audit_alert()

    def test_neutralize_script_runs_and_clears_the_target_secret_keys_and_service_user(self):
        """Runs the real queries Odoo.sh executes on a staging copy (a wrong table or column would abort it)."""
        from odoo.modules.neutralize import get_neutralization_queries
        login = 'invoice_sync_export'
        user = self.env['res.users'].search([('login', '=', login)], limit=1) or self.env['res.users'].create({
            'name': 'Neutralize Export', 'login': login,
            'group_ids': [(6, 0, [self.env.ref('base.group_portal').id,
                                  self.env.ref('isl_invoice_sync_source.group_invoice_sync_api').id])]})
        self.env['res.users.apikeys'].with_user(user)._generate('rpc', 'neutralize test', datetime.now() + timedelta(days=1))
        for name in (PARAM_SECRET, PARAM_ALERT_EMAIL, 'isl_invoice_sync.target_url', 'isl_invoice_sync.target_key'):
            self.params.set_param(name, 'value')
        self.params.set_param('isl_invoice_sync.enabled', 'True')
        self.env.flush_all()
        for query in get_neutralization_queries(['isl_invoice_sync_source']):
            self.env.cr.execute(query)
        self.env.invalidate_all()
        self.assertFalse(self.env['res.users'].with_context(active_test=False).search([('login', '=', login)]).active)
        self.assertFalse(self.env['res.users.apikeys'].sudo().search([('user_id', '=', user.id)]))
        for name in (PARAM_SECRET, PARAM_ALERT_EMAIL, 'isl_invoice_sync.target_url', 'isl_invoice_sync.target_key'):
            self.assertFalse(self.params.get_param(name), name)
        self.assertEqual(self.params.get_param('isl_invoice_sync.enabled'), 'False')


@tagged('post_install', '-at_install', 'bib', 'bib_unit')
class TestPushSigning(SyncExportCommon):
    """The push client signs each request when a shared secret is stored, and treats 403 as a setup problem."""

    def setUp(self):
        super().setUp()
        self.params = self.env['ir.config_parameter'].sudo()
        self.params.set_param('isl_invoice_sync.target_url', 'https://target.test:8019')
        self.params.set_param('isl_invoice_sync.target_db', 'bib_target_test')
        self.params.set_param('isl_invoice_sync.target_key', 'test-key-not-real')
        self.Queue = self.env['isl.invoice.sync.queue']

    def _send(self, payload):
        reply = MagicMock()
        reply.status = 200
        reply.read.return_value = b'{"status": "ok"}'
        reply.__enter__.return_value = reply
        with patch(f'{QUEUE_MODULE}.urlopen', return_value=reply) as opener:
            self.Queue._sync_http_post('https://target.test:8019/json/2/x/y', payload, {'Authorization': 'bearer k'})
        return opener.call_args.args[0]

    def test_request_is_signed_over_timestamp_and_exact_body(self):
        self.params.set_param(PARAM_SECRET, 'shared-secret')
        request = self._send({'requisition_no': 'INV/1'})
        stamp = request.get_header('X-sync-timestamp')
        expected = hmac.new(b'shared-secret', stamp.encode() + b'.' + b'/json/2/x/y.' + request.data, hashlib.sha256).hexdigest()
        self.assertEqual(request.get_header('X-sync-signature'), expected)
        self.assertEqual(json.loads(request.data), {'requisition_no': 'INV/1'})

    def test_request_is_not_signed_without_a_secret(self):
        request = self._send({'requisition_no': 'INV/1'})
        self.assertIsNone(request.get_header('X-sync-signature'))
        self.assertIsNone(request.get_header('X-sync-timestamp'))

    def test_403_from_the_target_is_retryable_so_a_setup_mistake_does_not_fail_invoices(self):
        with self.assertRaises(IslSyncTransportError) as ctx:
            self.Queue._sync_raise_for_status(403, {'message': 'This address is not allowed'})
        self.assertTrue(ctx.exception.retryable)
        self.assertIn('403', str(ctx.exception))

    def test_401_stays_fatal_and_422_stays_fatal(self):
        for status in (401, 422):
            with self.subTest(status=status), self.assertRaises(IslSyncTransportError) as ctx:
                self.Queue._sync_raise_for_status(status, {'message': 'no'})
            self.assertFalse(ctx.exception.retryable)
