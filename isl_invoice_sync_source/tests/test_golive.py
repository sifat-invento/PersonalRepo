from datetime import date
from unittest.mock import patch

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import SyncExportCommon
from odoo.addons.isl_invoice_sync_source.models.isl_invoice_sync_queue import IslSyncTransportError


@tagged('post_install', '-at_install', 'bib', 'bib_regression')
class TestGoLiveFixes(SyncExportCommon):
    """Fixes from the pre-go-live review: currency, HTTPS, Send again rights."""

    def _foreign_invoice(self, amount):
        company_currency = self.env.company.currency_id
        foreign = self.env.ref('base.EUR') if company_currency.name != 'EUR' else self.env.ref('base.USD')
        foreign.active = True
        self.foreign = foreign
        # 1 company-currency unit = 0.01 foreign, so 1 foreign = 100 in company currency
        self.env['res.currency.rate'].create({'name': date(2026, 1, 1), 'rate': 0.01, 'currency_id': foreign.id,
                                              'company_id': self.env.company.id})
        move = self.env['account.move'].create({
            'move_type': 'out_invoice', 'partner_id': self.customer.id, 'invoice_date': date(2026, 11, 1),
            'currency_id': foreign.id,
            'invoice_line_ids': [Command.create({'name': 'Service', 'quantity': 1, 'price_unit': amount})],
        })
        move.action_isl_ready()
        move.action_isl_verify()
        move.action_post()
        return move

    def _payload(self, move):
        return self.env['isl.invoice.sync.queue'].search([('move_id', '=', move.id)])._sync_push_payload()

    # ---- currency ------------------------------------------------------------------------------

    def test_foreign_currency_invoice_is_sent_in_company_currency(self):
        move = self._foreign_invoice(10.0)
        payload = self._payload(move)
        self.assertEqual(payload['currency'], self.env.company.currency_id.name)
        self.assertAlmostEqual(payload['total_accepted_amount'], move.amount_untaxed_signed, places=2)
        self.assertAlmostEqual(payload['total_accepted_amount'], 1000.0, places=2)
        self.assertEqual(payload['invoice_currency'], self.foreign.name)
        self.assertAlmostEqual(payload['invoice_amount_total'], move.amount_total, places=2)

    def test_company_currency_invoice_amounts_are_unchanged(self):
        move = self._post_invoice(amount=1000.0)
        payload = self._payload(move)
        self.assertEqual(payload['total_accepted_amount'], move.amount_untaxed)
        self.assertEqual(payload['total_tax'], move.amount_tax)
        self.assertEqual(payload['invoice_currency'], payload['currency'])

    # ---- HTTPS ---------------------------------------------------------------------------------

    def test_settings_refuse_a_plain_http_target_address(self):
        settings = self.env['res.config.settings'].create({'isl_sync_target_url': 'http://bibar.example.com'})
        with self.assertRaises(UserError):
            settings.execute()

    def test_settings_accept_https_and_local_http(self):
        for url in ('https://bibar.example.com', 'http://localhost:8019', 'http://127.0.0.1:8019'):
            with self.subTest(url=url):
                self.env['res.config.settings'].create({'isl_sync_target_url': url}).execute()
                self.assertEqual(self.env['ir.config_parameter'].sudo().get_param('isl_invoice_sync.target_url'), url)

    def test_transport_never_sends_the_key_over_plain_http(self):
        params = self.env['ir.config_parameter'].sudo()
        params.set_param('isl_invoice_sync.target_url', 'http://bibar.example.com')
        params.set_param('isl_invoice_sync.target_db', 'bibar')
        params.set_param('isl_invoice_sync.target_key', 'secret-key')
        Queue = self.env['isl.invoice.sync.queue']
        with patch.object(type(Queue), '_sync_http_post') as post, self.assertRaises(IslSyncTransportError):
            Queue._sync_target_post('ping', {})
        post.assert_not_called()

    # ---- Send again ----------------------------------------------------------------------------

    def test_send_again_is_offered_to_accounting_managers_only(self):
        action = self.env.ref('isl_invoice_sync_source.action_isl_invoice_sync_requeue')
        self.assertEqual(action.group_ids, self.env.ref('account.group_account_manager'))
