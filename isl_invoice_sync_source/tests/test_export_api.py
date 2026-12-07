from datetime import datetime, timedelta

from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from .common import SyncExportCommon

ENDPOINT = '/json/2/isl.invoice.sync.source/export_posted_invoices'


@tagged('post_install', '-at_install', 'bib', 'bib_e2e')
class TestInvoiceSyncExportApi(SyncExportCommon, HttpCase):
    """The export as the portal service user, over JSON-2 with a Bearer API key."""

    def setUp(self):
        super().setUp()
        self.api_user = self.env['res.users'].create({
            'name': 'Sync Service (Test)', 'login': 'sync_service_test',
            'password': 'sync-service-test-pw', 'group_ids': [(6, 0, [
                self.env.ref('base.group_portal').id,
                self.env.ref('isl_invoice_sync_source.group_invoice_sync_api').id,
            ])],
        })
        self.key = self.env['res.users.apikeys'].with_user(self.api_user)._generate(
            'rpc', 'sync test', datetime.now() + timedelta(days=1))
        self.invoice = self._post_invoice()

    def _headers(self, key=None):
        return {'Authorization': f'bearer {key or self.key}', 'X-Odoo-Database': self.env.cr.dbname}

    def test_portal_service_user_gets_the_export(self):
        response = self.url_open(ENDPOINT, json={'limit': 10}, headers=self._headers())
        self.assertEqual(response.status_code, 200, response.text[:300])
        result = response.json()
        names = [inv['source_ref'] for inv in result['invoices']]
        self.assertIn(self.invoice.name, names)

    @mute_logger('odoo.http')
    def test_no_key_is_rejected(self):
        response = self.url_open(ENDPOINT, json={'limit': 10},
                                 headers={'X-Odoo-Database': self.env.cr.dbname})
        self.assertEqual(response.status_code, 401)

    @mute_logger('odoo.http')
    def test_wrong_key_is_rejected(self):
        response = self.url_open(ENDPOINT, json={'limit': 10}, headers=self._headers('not-a-real-key'))
        self.assertEqual(response.status_code, 401)

    @mute_logger('odoo.http')
    def test_revoked_key_is_rejected(self):
        self.env['res.users.apikeys'].sudo().search([('user_id', '=', self.api_user.id)]).unlink()
        response = self.url_open(ENDPOINT, json={'limit': 10}, headers=self._headers())
        self.assertEqual(response.status_code, 401)

    @mute_logger('odoo.http')
    def test_portal_user_without_the_export_group_is_refused(self):
        plain = self.env['res.users'].create({
            'name': 'Plain Portal (Test)', 'login': 'plain_portal_test', 'password': 'plain-portal-test-pw',
            'group_ids': [(6, 0, [self.env.ref('base.group_portal').id])],
        })
        key = self.env['res.users.apikeys'].with_user(plain)._generate(
            'rpc', 'plain', datetime.now() + timedelta(days=1))
        response = self.url_open(ENDPOINT, json={'limit': 10}, headers=self._headers(key))
        self.assertNotEqual(response.status_code, 200)

    @mute_logger('odoo.http')
    def test_internal_fields_are_not_exposed(self):
        response = self.url_open(ENDPOINT, json={'limit': 10}, headers=self._headers())
        body = response.text
        for forbidden in ('password', 'api_key', 'access_token', 'company_id', 'partner_bank'):
            self.assertNotIn(forbidden, body)
