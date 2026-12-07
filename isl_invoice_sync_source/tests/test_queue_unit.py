from datetime import date, timedelta
from unittest.mock import patch

from odoo import Command, fields
from odoo.tests import tagged

from odoo.addons.isl_invoice_sync_source.models.isl_invoice_sync_queue import (
    IslInvoiceSyncQueue, IslSyncTransportError)

from .common import SyncExportCommon


def ok_transport(payload):
    return {'status': 'created', 'target_id': 7, 'target_name': 'INV/T/0007'}


def retry_transport(payload):
    raise IslSyncTransportError('target timeout', retryable=True)


def fatal_transport(payload):
    raise IslSyncTransportError('validation failed', retryable=False)


@tagged('post_install', '-at_install', 'bib', 'bib_unit')
class TestInvoiceSyncQueueUnit(SyncExportCommon):

    def setUp(self):
        super().setUp()
        self.Queue = self.env['isl.invoice.sync.queue']
        self.Log = self.env['isl.invoice.sync.log']
        self.set_param('isl_invoice_sync.enabled', True)

    def set_param(self, key, value):
        self.env['ir.config_parameter'].sudo().set_param(key, str(value))

    def queue_of(self, move):
        return self.Queue.sudo().search([('move_id', '=', move.id)])

    # ---- enqueue on post -----------------------------------------------------------------------

    def test_posting_a_customer_invoice_queues_it_once(self):
        move = self._post_invoice()
        queue = self.queue_of(move)
        self.assertEqual(len(queue), 1)
        self.assertEqual(queue.state, 'pending')
        self.assertEqual(queue.move_id, move)

    def test_draft_invoice_is_not_queued(self):
        draft = self.env['account.move'].create({
            'move_type': 'out_invoice', 'partner_id': self.customer.id,
            'invoice_line_ids': [(0, 0, {'name': 'Draft', 'quantity': 1, 'price_unit': 10})]})
        self.assertFalse(self.queue_of(draft))

    def test_enqueue_is_idempotent(self):
        move = self._post_invoice()
        self.Queue._sync_enqueue(move)
        self.Queue._sync_enqueue(move)
        self.assertEqual(len(self.queue_of(move)), 1)

    # ---- payload -------------------------------------------------------------------------------

    def test_push_payload_maps_the_sync_fields(self):
        move = self._post_invoice(amount=1000.0)
        payload = self.queue_of(move)._sync_push_payload()
        self.assertEqual(payload['requisition_no'], move.name)
        self.assertEqual(payload['total_accepted_amount'], move.amount_untaxed)
        self.assertEqual(payload['total_tax'], move.amount_tax)
        self.assertEqual(payload['invoice_date'], '2026-11-01')
        self.assertEqual(payload['customer_id'], self.customer.isl_customer_code)
        self.assertEqual(payload['partner_group'], 'Sync Test Group')
        self.assertEqual(payload['customer_group'], 'Sync Test Retail')
        self.assertEqual(payload['department'], 'Sync Test Sales')
        self.assertNotIn('po_number', payload)

    def test_child_billing_contact_uses_the_parent_customer_code(self):
        child = self.env['res.partner'].create({
            'name': 'Child Billing', 'parent_id': self.customer.id, 'type': 'invoice'})
        move = self._post_invoice(partner=child)
        payload = self.queue_of(move)._sync_push_payload()
        self.assertTrue(self.customer.isl_customer_code)
        self.assertEqual(payload['customer_id'], self.customer.isl_customer_code)
        self.assertEqual(payload['customer_name'], self.customer.name)

    def test_legacy_customer_code_is_sent_as_customer_id(self):
        self.customer.isl_legacy_customer_code = ' OLD-1001 '
        child = self.env['res.partner'].create({
            'name': 'Child Billing Legacy', 'parent_id': self.customer.id, 'type': 'invoice'})
        for partner in (self.customer, child):
            payload = self.queue_of(self._post_invoice(partner=partner))._sync_push_payload()
            self.assertEqual(payload['customer_id'], 'OLD-1001')

    def test_payment_term_of_the_posted_invoice_is_sent(self):
        term = self.env['account.payment.term'].create({'name': 'Sync Test 45 Days'})
        move = self.env['account.move'].create({
            'move_type': 'out_invoice',
            'partner_id': self.customer.id,
            'invoice_date': date(2026, 11, 1),
            'invoice_payment_term_id': term.id,
            'invoice_line_ids': [Command.create({'name': 'Service', 'quantity': 1, 'price_unit': 100.0})],
        })
        move.action_isl_ready()
        move.action_isl_verify()
        move.action_post()
        self.assertEqual(self.queue_of(move)._sync_push_payload()['payment_term'], 'Sync Test 45 Days')

    # ---- batch outcome --------------------------------------------------------------------------

    def test_success_marks_done_with_target_reference(self):
        move = self._post_invoice()
        self.Queue._sync_run_batch(transport=ok_transport)
        queue = self.queue_of(move)
        self.assertEqual(queue.state, 'done')
        self.assertEqual(queue.target_invoice_id, 7)
        self.assertEqual(queue.target_invoice_name, 'INV/T/0007')
        self.assertEqual(queue.attempt_count, 1)
        self.assertFalse(queue.last_error)

    def test_retryable_error_schedules_retry_with_backoff(self):
        move = self._post_invoice()
        self.Queue._sync_run_batch(transport=retry_transport)
        queue = self.queue_of(move)
        self.assertEqual(queue.state, 'retry')
        self.assertEqual(queue.attempt_count, 1)
        self.assertEqual(queue.last_error, 'target timeout')
        now = fields.Datetime.now()
        self.assertGreater(queue.next_attempt_at, now + timedelta(minutes=1))
        self.assertLess(queue.next_attempt_at, now + timedelta(minutes=3))

    def test_backoff_doubles_and_is_capped_at_six_hours(self):
        self.assertEqual(self.Queue._sync_backoff_minutes(1), 2)
        self.assertEqual(self.Queue._sync_backoff_minutes(2), 4)
        self.assertEqual(self.Queue._sync_backoff_minutes(3), 8)
        self.assertEqual(self.Queue._sync_backoff_minutes(20), 360)

    def test_retries_stop_at_max_attempts_and_then_fail(self):
        self.set_param('isl_invoice_sync.max_attempts', 2)
        move = self._post_invoice()
        self.Queue._sync_run_batch(transport=retry_transport)
        self.queue_of(move).sudo().write({'next_attempt_at': fields.Datetime.now() - timedelta(minutes=1)})
        self.Queue._sync_run_batch(transport=retry_transport)
        queue = self.queue_of(move)
        self.assertEqual(queue.state, 'failed')
        self.assertEqual(queue.attempt_count, 2)
        self.assertFalse(queue.next_attempt_at)

    def test_fatal_error_fails_immediately(self):
        move = self._post_invoice()
        self.Queue._sync_run_batch(transport=fatal_transport)
        queue = self.queue_of(move)
        self.assertEqual(queue.state, 'failed')
        self.assertEqual(queue.attempt_count, 1)
        self.assertEqual(queue.last_error, 'validation failed')

    def test_requeue_resets_a_failed_row(self):
        move = self._post_invoice()
        self.Queue._sync_run_batch(transport=fatal_transport)
        queue = self.queue_of(move)
        queue.action_requeue()
        self.assertEqual(queue.state, 'pending')
        self.assertEqual(queue.attempt_count, 0)
        self.assertFalse(queue.last_error)

    def test_batch_size_is_respected(self):
        self.set_param('isl_invoice_sync.batch_size', 1)
        self._post_invoice()
        self._post_invoice()
        self.Queue._sync_run_batch(transport=ok_transport)
        self.assertEqual(self.Queue.sudo().search_count([('state', '=', 'done')]), 1)
        self.assertEqual(self.Queue.sudo().search_count([('state', '=', 'pending')]), 1)

    def test_stuck_sending_row_is_recovered_to_retry(self):
        move = self._post_invoice()
        queue = self.queue_of(move)
        queue.sudo().write({'state': 'sending', 'last_sent_at': fields.Datetime.now() - timedelta(minutes=30)})
        self.Queue._sync_recover_stuck()
        self.assertEqual(queue.state, 'retry')

    # ---- logs ----------------------------------------------------------------------------------

    def test_each_attempt_writes_request_and_response_logs_without_personal_data(self):
        move = self._post_invoice()
        queue = self.queue_of(move)
        self.Queue._sync_run_batch(transport=ok_transport)
        logs = self.Log.sudo().search([('queue_id', '=', queue.id)])
        self.assertEqual(set(logs.mapped('direction')), {'request', 'response'})
        for log in logs:
            self.assertNotIn(self.customer.email, log.summary or '')
            self.assertNotIn(self.customer.name, log.summary or '')

    def test_log_retention_deletes_only_rows_older_than_the_setting(self):
        self.set_param('isl_invoice_sync.log_retention_days', 30)
        move = self._post_invoice()
        queue = self.queue_of(move)
        old = self.Log.sudo().create({'queue_id': queue.id, 'direction': 'request', 'summary': 'old'})
        new = self.Log.sudo().create({'queue_id': queue.id, 'direction': 'request', 'summary': 'new'})
        self.env.cr.execute("UPDATE isl_invoice_sync_log SET timestamp = %s WHERE id = %s",
                            [fields.Datetime.now() - timedelta(days=45), old.id])
        self.env.invalidate_all()
        self.Log._sync_purge_logs()
        self.assertFalse(self.Log.sudo().browse(old.id).exists())
        self.assertTrue(self.Log.sudo().browse(new.id).exists())

    # ---- switch --------------------------------------------------------------------------------

    def test_disabled_switch_stops_the_cron_worker(self):
        self.set_param('isl_invoice_sync.enabled', False)
        move = self._post_invoice()
        self.Queue._cron_sync_run()
        self.assertEqual(self.queue_of(move).state, 'pending')
