from unittest.mock import patch
from urllib.error import URLError

from odoo.tests import tagged

from odoo.addons.isl_invoice_sync_source.models.isl_invoice_sync_queue import IslSyncTransportError

from .common import SyncExportCommon


@tagged('post_install', '-at_install', 'bib', 'bib_unit')
class TestInvoiceSyncTransportUnit(SyncExportCommon):
    """The JSON-2 push client: how each HTTP outcome maps to queue states. HTTP itself is mocked here."""

    def setUp(self):
        super().setUp()
        params = self.env['ir.config_parameter'].sudo()
        params.set_param('isl_invoice_sync.target_url', 'https://target.test:8019')
        params.set_param('isl_invoice_sync.target_db', 'bib_target_test')
        params.set_param('isl_invoice_sync.target_key', 'test-key-not-real')
        self.Queue = self.env['isl.invoice.sync.queue']

    def _send(self, status, body):
        with patch.object(type(self.Queue), '_sync_http_post', return_value=(status, body)) as post:
            result = self.Queue._sync_transport_default({'requisition_no': 'INV/X/1'})
        return result, post

    def test_success_returns_the_target_result(self):
        result, post = self._send(200, {'status': 'created', 'target_id': 5, 'partner_action': 'created'})
        self.assertEqual(result['status'], 'created')
        self.assertEqual(result['target_id'], 5)
        url, body, headers = post.call_args.args
        self.assertEqual(url, 'https://target.test:8019/json/2/bib.invoice.sync.receiver/receive')
        self.assertEqual(headers['Authorization'], 'bearer test-key-not-real')
        self.assertEqual(headers['X-Odoo-Database'], 'bib_target_test')
        self.assertEqual(body['requisition_no'], 'INV/X/1')

    def test_rejected_payload_is_fatal(self):
        with self.assertRaises(IslSyncTransportError) as ctx:
            self._send(422, {'message': "'total_accepted_amount' cannot be negative."})
        self.assertFalse(ctx.exception.retryable)
        self.assertIn('cannot be negative', str(ctx.exception))

    def test_bad_key_is_fatal(self):
        with self.assertRaises(IslSyncTransportError) as ctx:
            self._send(401, {'message': 'User not authenticated'})
        self.assertFalse(ctx.exception.retryable)

    def test_target_server_error_is_retryable(self):
        with self.assertRaises(IslSyncTransportError) as ctx:
            self._send(503, {'message': 'busy'})
        self.assertTrue(ctx.exception.retryable)

    def test_network_failure_is_retryable(self):
        with patch.object(type(self.Queue), '_sync_http_post', side_effect=URLError('connection refused')):
            with self.assertRaises(IslSyncTransportError) as ctx:
                self.Queue._sync_transport_default({'requisition_no': 'INV/X/2'})
        self.assertTrue(ctx.exception.retryable)

    def test_missing_configuration_is_retryable_not_silent(self):
        self.env['ir.config_parameter'].sudo().set_param('isl_invoice_sync.target_url', '')
        with self.assertRaises(IslSyncTransportError) as ctx:
            self.Queue._sync_transport_default({'requisition_no': 'INV/X/3'})
        self.assertTrue(ctx.exception.retryable)
        self.assertIn('not configured', str(ctx.exception))
