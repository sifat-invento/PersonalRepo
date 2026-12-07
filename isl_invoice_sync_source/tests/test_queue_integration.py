from odoo.tests import tagged

from .common import SyncExportCommon


@tagged('post_install', '-at_install', 'bib', 'bib_e2e')
class TestInvoiceSyncQueueFlow(SyncExportCommon):
    """Posting through the BIB workflow queues the invoice; the cron worker delivers it; the export still shows it."""

    def test_posted_invoice_flows_from_queue_to_done_through_the_cron(self):
        env = self.env
        env['ir.config_parameter'].sudo().set_param('isl_invoice_sync.enabled', 'True')
        move = self._post_invoice(amount=2500.0)
        queue = env['isl.invoice.sync.queue'].sudo().search([('move_id', '=', move.id)])
        self.assertEqual(queue.state, 'pending')

        def fake_target(payload):
            self.assertEqual(payload['requisition_no'], move.name)
            return {'status': 'created', 'target_id': 99, 'target_name': 'INV/BIB/0099'}

        # The cron entry point commits per row (production only); the batch logic is exercised here directly
        env['isl.invoice.sync.queue']._sync_run_batch(transport=fake_target)
        self.assertEqual(queue.state, 'done')
        self.assertEqual(queue.target_invoice_name, 'INV/BIB/0099')

    def test_export_still_lists_the_queued_invoice(self):
        move = self._post_invoice()
        names = [inv['source_ref'] for inv in self._export()['invoices']]
        self.assertIn(move.name, names)
