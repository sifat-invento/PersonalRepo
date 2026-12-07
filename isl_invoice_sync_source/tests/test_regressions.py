from datetime import datetime, timedelta

from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install', 'bib', 'bib_regression')
class TestInvoiceSyncRegressions(TransactionCase):

    def test_plain_portal_user_is_refused_not_given_an_empty_export(self):
        """Found by the API test on bib_sync_test: a portal user without the export group got HTTP 200 with an
        empty list. Must be an AccessError, so a missing group can never look like a successful empty sync."""
        plain = self.env['res.users'].create({
            'name': 'Plain Portal (Regression)', 'login': 'plain_portal_regression',
            'password': 'plain-portal-regression-pw',
            'group_ids': [(6, 0, [self.env.ref('base.group_portal').id])],
        })
        with self.assertRaises(AccessError):
            self.env['isl.invoice.sync.source'].with_user(plain).export_posted_invoices()
