from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import SyncExportCommon

CONTRACT_KEYS = {'contract_version', 'invoices', 'next_cursor', 'has_more'}
INVOICE_KEYS = {'source_ref', 'invoice_date', 'currency', 'amount_untaxed', 'amount_tax', 'amount_total',
                'updated_at', 'customer'}
CUSTOMER_KEYS = {'customer_id', 'name', 'email', 'phone', 'partner_group', 'customer_group', 'department'}


@tagged('post_install', '-at_install', 'bib', 'bib_unit')
class TestInvoiceSyncExportUnit(SyncExportCommon):

    def test_only_posted_customer_invoices_are_exported(self):
        posted = self._post_invoice(amount=500)
        draft = self.env['account.move'].create({
            'move_type': 'out_invoice', 'partner_id': self.customer.id,
            'invoice_line_ids': [(0, 0, {'name': 'Draft line', 'quantity': 1, 'price_unit': 10})]})
        cancelled = self.env['account.move'].create({
            'move_type': 'out_invoice', 'partner_id': self.customer.id,
            'invoice_line_ids': [(0, 0, {'name': 'Cancel line', 'quantity': 1, 'price_unit': 10})]})
        cancelled.button_cancel()
        names = [inv['source_ref'] for inv in self._export()['invoices']]
        self.assertIn(posted.name, names)
        self.assertNotIn(draft.name or '/', names)
        self.assertNotIn(cancelled.name or '/', names)

    def test_response_contract_keys_are_exact(self):
        self._post_invoice()
        result = self._export()
        self.assertEqual(set(result.keys()), CONTRACT_KEYS)
        self.assertEqual(result['contract_version'], 1)
        invoice = result['invoices'][0]
        self.assertEqual(set(invoice.keys()), INVOICE_KEYS)
        self.assertEqual(set(invoice['customer'].keys()), CUSTOMER_KEYS)

    def test_invoice_values_are_mapped_for_the_sync_payload(self):
        move = self._post_invoice(amount=1000.0, invoice_date=self._date('2026-11-01'))
        invoice = next(inv for inv in self._export()['invoices'] if inv['source_ref'] == move.name)
        self.assertEqual(invoice['invoice_date'], '2026-11-01')
        self.assertEqual(invoice['currency'], move.currency_id.name)
        self.assertEqual(invoice['amount_untaxed'], move.amount_untaxed)
        self.assertEqual(invoice['amount_tax'], move.amount_tax)
        self.assertEqual(invoice['amount_total'], move.amount_total)
        self.assertRegex(invoice['updated_at'], r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$')

    def test_customer_block_carries_code_and_groups(self):
        move = self._post_invoice()
        customer = next(inv for inv in self._export()['invoices'] if inv['source_ref'] == move.name)['customer']
        self.assertEqual(customer['customer_id'], self.customer.isl_customer_code)
        self.assertEqual(customer['name'], 'Sync Customer One')
        self.assertEqual(customer['email'], 'synccustomerone@example.com')
        self.assertEqual(customer['partner_group'], 'Sync Test Group')
        self.assertEqual(customer['customer_group'], 'Sync Test Retail')
        self.assertEqual(customer['department'], 'Sync Test Sales')

    def test_customer_id_is_the_legacy_code_when_set(self):
        self.customer.isl_legacy_customer_code = 'OLD-2002'
        move = self._post_invoice()
        customer = next(inv for inv in self._export()['invoices'] if inv['source_ref'] == move.name)['customer']
        self.assertEqual(customer['customer_id'], 'OLD-2002')

    def test_customer_id_is_false_when_partner_has_no_code(self):
        self.customer.sudo().write({'isl_customer_code': False})
        move = self._post_invoice()
        customer = next(inv for inv in self._export()['invoices'] if inv['source_ref'] == move.name)['customer']
        self.assertFalse(customer['customer_id'])

    def test_default_limit_is_fifty_and_pages_report_has_more(self):
        for _ in range(3):
            self._post_invoice()
        page = self._export(limit=2)
        self.assertEqual(len(page['invoices']), 2)
        self.assertTrue(page['has_more'])
        self.assertTrue(page['next_cursor'])

    def test_limit_is_clamped_to_two_hundred(self):
        self.assertLessEqual(len(self._export(limit=500)['invoices']), 200)

    def test_limit_below_one_is_rejected(self):
        with self.assertRaises(UserError):
            self._export(limit=0)

    def test_invalid_since_is_rejected(self):
        with self.assertRaises(UserError):
            self._export(since='yesterday')

    def test_invalid_cursor_is_rejected(self):
        with self.assertRaises(UserError):
            self._export(cursor='not-a-cursor')

    def test_since_includes_only_invoices_written_at_or_after_it(self):
        old = self._post_invoice()
        new = self._post_invoice()
        self.env.cr.execute("UPDATE account_move SET write_date = '2026-01-01 00:00:00' WHERE id = %s", [old.id])
        self.env.cr.execute("UPDATE account_move SET write_date = '2026-06-01 00:00:00' WHERE id = %s", [new.id])
        self.env.invalidate_all()
        names = [inv['source_ref'] for inv in self._export(since='2026-03-01T00:00:00Z')['invoices']]
        self.assertIn(new.name, names)
        self.assertNotIn(old.name, names)

    def test_cursor_walks_all_pages_without_duplicates_or_gaps(self):
        moves = self.env['account.move']
        for _ in range(5):
            moves |= self._post_invoice()
        # identical write_date on all rows forces the id tie-breaker in the cursor
        self.env.cr.execute("UPDATE account_move SET write_date = '2026-06-01 10:00:00' WHERE id IN %s",
                            [tuple(moves.ids)])
        self.env.invalidate_all()
        seen, cursor = [], None
        for _ in range(10):
            page = self._export(limit=2, cursor=cursor)
            seen += [inv['source_ref'] for inv in page['invoices']]
            cursor = page['next_cursor']
            if not page['has_more']:
                break
        self.assertEqual(sorted(seen), sorted(moves.mapped('name')))
        self.assertEqual(len(seen), len(set(seen)))

    def _date(self, text):
        from datetime import date
        return date.fromisoformat(text)
