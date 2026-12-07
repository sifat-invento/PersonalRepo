from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.tests import tagged

from .common import SyncExportCommon

PARAM = 'isl_invoice_sync.'


@tagged('post_install', '-at_install', 'bib', 'bib_unit')
class TestTargetKeyRotation(SyncExportCommon):
    """Connection settings, Test connection and the daily key renewal against the target. HTTP is mocked."""

    def setUp(self):
        super().setUp()
        self.params = self.env['ir.config_parameter'].sudo()
        self.params.set_param(PARAM + 'target_url', 'https://target.test:8019')
        self.params.set_param(PARAM + 'target_db', 'bib_target_test')
        self.params.set_param(PARAM + 'target_key', 'old-key')
        self.params.set_param(PARAM + 'target_key_expires', False)
        self.Queue = self.env['isl.invoice.sync.queue']

    def _expires_in(self, days):
        return fields.Datetime.to_string(fields.Datetime.now() + timedelta(days=days))

    def _patched(self, *responses):
        return patch.object(type(self.Queue), '_sync_http_post', side_effect=list(responses))

    # ---- settings --------------------------------------------------------------------------------

    def test_settings_store_the_connection_and_a_new_key_forgets_the_old_expiry(self):
        self.params.set_param(PARAM + 'target_key_expires', self._expires_in(50))
        settings = self.env['res.config.settings'].create({
            'isl_sync_target_url': 'https://bibar.example.com',
            'isl_sync_target_db': 'bibar_prod',
            'isl_sync_target_key': 'pasted-key',
        })
        settings.execute()
        self.assertEqual(self.params.get_param(PARAM + 'target_url'), 'https://bibar.example.com')
        self.assertEqual(self.params.get_param(PARAM + 'target_db'), 'bibar_prod')
        self.assertEqual(self.params.get_param(PARAM + 'target_key'), 'pasted-key')
        self.assertFalse(self.params.get_param(PARAM + 'target_key_expires'))

    def test_saving_settings_with_the_same_key_keeps_the_expiry(self):
        expiry = self._expires_in(50)
        self.params.set_param(PARAM + 'target_key_expires', expiry)
        self.env['res.config.settings'].create({}).execute()
        self.assertEqual(self.params.get_param(PARAM + 'target_key_expires'), expiry)

    def test_test_connection_reports_success_and_learns_the_expiry(self):
        expiry = self._expires_in(80)
        with self._patched((200, {'status': 'ok', 'user': 'invoice_sync_receiver', 'key_expires_at': expiry})) as post:
            action = self.env['res.config.settings'].create({}).action_isl_sync_test_connection()
        self.assertTrue(post.call_args.args[0].endswith('/json/2/bib.invoice.sync.receiver/ping'))
        self.assertEqual(action['params']['type'], 'success')
        self.assertEqual(self.params.get_param(PARAM + 'target_key_expires'), expiry)

    def test_test_connection_reports_a_wrong_key(self):
        with self._patched((401, {'message': 'Invalid apikey'})):
            action = self.env['res.config.settings'].create({}).action_isl_sync_test_connection()
        self.assertEqual(action['params']['type'], 'danger')
        self.assertIn('401', action['params']['message'])

    # ---- daily renewal -------------------------------------------------------------------------

    def test_key_close_to_expiry_is_renewed_and_stored(self):
        self.params.set_param(PARAM + 'target_key_expires', self._expires_in(10))
        new_expiry = self._expires_in(90)
        with self._patched((200, {'key': 'new-key', 'expires_at': new_expiry})) as post:
            self.Queue._cron_sync_rotate_key(commit=False)
        self.assertTrue(post.call_args.args[0].endswith('/json/2/bib.invoice.sync.receiver/rotate_key'))
        self.assertEqual(post.call_args.args[2]['Authorization'], 'bearer old-key')
        self.assertEqual(self.params.get_param(PARAM + 'target_key'), 'new-key')
        self.assertEqual(self.params.get_param(PARAM + 'target_key_expires'), new_expiry)

    def test_key_far_from_expiry_is_left_alone(self):
        self.params.set_param(PARAM + 'target_key_expires', self._expires_in(60))
        with self._patched() as post:
            self.Queue._cron_sync_rotate_key(commit=False)
        post.assert_not_called()
        self.assertEqual(self.params.get_param(PARAM + 'target_key'), 'old-key')

    def test_unknown_expiry_is_learned_first_then_renewed_when_due(self):
        with self._patched((200, {'status': 'ok', 'key_expires_at': self._expires_in(3)}),
                           (200, {'key': 'new-key', 'expires_at': self._expires_in(90)})) as post:
            self.Queue._cron_sync_rotate_key(commit=False)
        self.assertEqual(post.call_count, 2)
        self.assertEqual(self.params.get_param(PARAM + 'target_key'), 'new-key')

    def test_nothing_happens_when_bibar_is_not_configured(self):
        self.params.set_param(PARAM + 'target_key', False)
        with self._patched() as post:
            self.Queue._cron_sync_rotate_key(commit=False)
        post.assert_not_called()

    def _manager_notices(self):
        return self.env['mail.message'].sudo().search_count([('subject', 'ilike', 'Invoice Sync key')])

    def test_failed_renewal_close_to_expiry_warns_the_accounting_managers(self):
        self.params.set_param(PARAM + 'target_key_expires', self._expires_in(5))
        before = self._manager_notices()
        with self._patched((401, {'message': 'Invalid apikey'})):
            self.Queue._cron_sync_rotate_key(commit=False)
        self.assertEqual(self._manager_notices(), before + 1)
        self.assertEqual(self.params.get_param(PARAM + 'target_key'), 'old-key')

    def test_temporary_failure_far_from_the_warning_window_does_not_warn(self):
        self.params.set_param(PARAM + 'target_key_expires', self._expires_in(12))
        before = self._manager_notices()
        with self._patched((503, {'message': 'busy'})):
            self.Queue._cron_sync_rotate_key(commit=False)
        self.assertEqual(self._manager_notices(), before)

    def test_renewal_scheduled_action_exists_and_runs_daily(self):
        cron = self.env.ref('isl_invoice_sync_source.cron_isl_invoice_sync_rotate_key')
        self.assertEqual((cron.interval_number, cron.interval_type), (1, 'days'))
        self.assertTrue(cron.active)
