from unittest.mock import MagicMock, patch
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from .common import SyncExportCommon
from odoo.addons.isl_invoice_sync_source.models.isl_invoice_sync_queue import IslSyncTransportError


@tagged('post_install', '-at_install', 'bib', 'bib_regression')
class TestExportHardening(SyncExportCommon):
    """Regressions from the API security and bug review on the source side."""

    def _sync_user(self):
        group = self.env.ref('isl_invoice_sync_source.group_invoice_sync_api')
        portal = self.env.ref('base.group_portal')
        return self.env['res.users'].sudo().create({
            'name': 'Hardening Sync', 'login': 'hardening_sync_user', 'group_ids': [(6, 0, [group.id, portal.id])]})

    def test_service_user_sees_no_other_customers_invoices_or_partners(self):
        """Portal rules keep the service user to its own records; the export method is the only bulk path."""
        self._post_invoice()
        user = self._sync_user()
        self.assertFalse(self.env['account.move'].with_user(user).search([('move_type', '=', 'out_invoice')]))
        partners = self.env['res.partner'].with_user(user).search([('customer_rank', '>', 0)])
        self.assertNotIn(self.customer, partners)

    def test_service_user_still_gets_the_export(self):
        move = self._post_invoice()
        user = self._sync_user()
        result = self.env['isl.invoice.sync.source'].with_user(user).export_posted_invoices()
        self.assertIn(move.name, [inv['source_ref'] for inv in result['invoices']])

    def test_child_contact_export_carries_the_customer_code_like_the_push(self):
        self.customer.isl_customer_code = 'HARD-CODE'
        child = self.env['res.partner'].create({'name': 'Hardening Child', 'type': 'invoice',
                                                'parent_id': self.customer.id})
        move = self._post_invoice(partner=child)
        export_code = next(inv['customer']['customer_id'] for inv in self._export()['invoices']
                           if inv['source_ref'] == move.name)
        queue = self.env['isl.invoice.sync.queue'].search([('move_id', '=', move.id)])
        self.assertEqual(export_code, queue._sync_push_payload()['customer_id'])
        self.assertEqual(export_code, 'HARD-CODE')

    def test_non_integer_limit_is_rejected(self):
        for value in (2.7, True, '2.7'):
            with self.subTest(limit=value), self.assertRaises(UserError):
                self._export(limit=value)

    def test_out_of_range_since_is_a_client_error_not_a_server_error(self):
        with self.assertRaises(UserError):
            self._export(since='0001-01-01T00:00:00+14:00')

    def test_cancelled_invoice_is_not_sent_to_the_target(self):
        move = self._post_invoice()
        move.button_cancel()
        calls = []
        def record(payload):
            calls.append(payload['requisition_no'])
            return {'status': 'created', 'target_id': 1}
        self.env['isl.invoice.sync.queue']._sync_run_batch(transport=record)
        self.assertNotIn(move.name, calls)
        queue = self.env['isl.invoice.sync.queue'].search([('move_id', '=', move.id)])
        self.assertEqual(queue.state, 'failed')

    def test_transport_crash_counts_an_attempt_and_does_not_block_the_batch(self):
        first = self._post_invoice()
        second = self._post_invoice()
        calls = []
        def flaky(payload):
            calls.append(payload['requisition_no'])
            if len(calls) == 1:
                raise ValueError('bad json from target')
            return {'status': 'created', 'target_id': 2}
        self.env['isl.invoice.sync.queue']._sync_run_batch(transport=flaky)
        states = self.env['isl.invoice.sync.queue'].search([('move_id', 'in', [first.id, second.id])])
        self.assertEqual(sorted(states.mapped('state')), ['done', 'retry'])
        retried = states.filtered(lambda q: q.state == 'retry')
        self.assertEqual(retried.attempt_count, 1)
        self.assertTrue(retried.last_error)

    def test_non_json_success_body_is_retryable(self):
        Queue = self.env['isl.invoice.sync.queue']
        params = self.env['ir.config_parameter'].sudo()
        params.set_param('isl_invoice_sync.target_url', 'https://target.test:8019')
        params.set_param('isl_invoice_sync.target_db', 'bib_target_test')
        params.set_param('isl_invoice_sync.target_key', 'test-key-not-real')
        response = MagicMock()
        response.status = 200
        response.read.return_value = b'<html>maintenance</html>'
        response.__enter__.return_value = response
        with patch('odoo.addons.isl_invoice_sync_source.models.isl_invoice_sync_queue.urlopen', return_value=response):
            with self.assertRaises(IslSyncTransportError) as ctx:
                Queue._sync_transport_default({'requisition_no': 'INV/X/2'})
        self.assertTrue(ctx.exception.retryable)

    def test_batch_claim_only_takes_rows_still_waiting(self):
        self.assertIn("state IN ('pending', 'retry')", self.env['isl.invoice.sync.queue']._sync_claim_sql())

    def test_neutralize_script_switches_sync_off_and_clears_the_target(self):
        import os
        path = os.path.join(os.path.dirname(__file__), '..', 'data', 'neutralize.sql')
        with open(path) as handle:
            sql = handle.read()
        self.assertIn("'isl_invoice_sync.enabled'", sql)
        self.assertIn("'isl_invoice_sync.target_key'", sql)

    def test_export_group_has_no_generic_model_access_beyond_the_export_method(self):
        group = self.env.ref('isl_invoice_sync_source.group_invoice_sync_api')
        rows = self.env['ir.model.access'].sudo().search([('group_id', '=', group.id)])
        self.assertEqual(rows.mapped('model_id.model'), ['isl.invoice.sync.source'])

    def test_generic_export_rules_are_removed(self):
        for xmlid in ('rule_account_move_invoice_sync_api', 'rule_res_partner_invoice_sync_api'):
            self.assertFalse(self.env.ref('isl_invoice_sync_source.' + xmlid, raise_if_not_found=False), xmlid)
