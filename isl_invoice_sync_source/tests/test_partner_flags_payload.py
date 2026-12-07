from odoo.tests import tagged

from .common import SyncExportCommon


@tagged('post_install', '-at_install', 'bib', 'bib_unit')
class TestPayloadPartnerFlags(SyncExportCommon):
    """Track Bill Submission and Track Blocked of the customer travel with every invoice."""

    def _payload(self, move):
        return self.env['isl.invoice.sync.queue'].search([('move_id', '=', move.id)])._sync_push_payload()

    def test_billing_group_sends_track_bill_submission(self):
        group = self.env['isl.partner.group'].create({
            'name': 'Sync Flag Billing', 'code': 'SYNC-FB', 'country_id': self.env.ref('base.bd').id,
            'track_bill_submission': True})
        customer = self._make_customer('Sync Flag Customer', isl_partner_group_id=group.id)
        payload = self._payload(self._post_invoice(partner=customer))
        self.assertIs(payload['track_bill_submission'], True)
        self.assertIs(payload['track_blocked'], False)

    def test_customer_without_flags_sends_false_booleans(self):
        payload = self._payload(self._post_invoice(amount=300.0))
        self.assertIs(payload['track_bill_submission'], False)
        self.assertIs(payload['track_blocked'], False)
