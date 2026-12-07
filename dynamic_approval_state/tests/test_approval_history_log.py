from odoo import Command
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestApprovalHistoryLog(TransactionCase):
    """Each approval step is also recorded in the Approval History app."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        internal = cls.env.ref('base.group_user')
        cls.requester = cls.env['res.users'].create({
            'name': 'Requester', 'login': 'dah_requester',
            'group_ids': [Command.set([internal.id, cls.env.ref('base.group_partner_manager').id])],
        })
        cls.manager = cls.env['res.users'].create({
            'name': 'Manager', 'login': 'dah_manager', 'group_ids': [Command.set(internal.ids)]})
        cls.ceo = cls.env['res.users'].create({
            'name': 'CEO', 'login': 'dah_ceo', 'group_ids': [Command.set(internal.ids)]})
        cls.rule = cls.env['dynamic.approval.rule'].create({
            'name': 'Archive companies',
            'model_id': cls.env['ir.model']._get('res.partner').id,
            'method_name': 'action_archive',
            'button_label': 'Archive',
            'level_ids': [Command.create({'name': 'Manager', 'user_ids': cls.manager.ids}),
                          Command.create({'name': 'CEO', 'user_ids': cls.ceo.ids})],
        })
        cls.partner = cls.env['res.partner'].create({'name': 'Big Co', 'is_company': True})

    def _click(self):
        return self.env['dynamic.approval.rule'].with_user(self.requester)._approval_check(
            'res.partner', 'action_archive', self.partner.ids, {})

    def _history(self):
        return self.env['approval.history'].search(
            [('res_model', '=', 'res.partner'), ('res_id', '=', self.partner.id),
             ('dyn_request_id', '!=', False)],
            order='id')

    def _request(self):
        return self.env['dynamic.approval.request'].search(
            [('res_model', '=', 'res.partner'), ('res_id', '=', self.partner.id)], limit=1)

    def test_full_flow_is_in_approval_history(self):
        self._click()
        request = self._request()
        request.with_user(self.manager).action_approve(note='Fine for me')
        request.with_user(self.ceo).action_approve()
        allowed, approved, notification = self._click()
        approved._mark_done()

        history = self._history()
        self.assertEqual(history.mapped('action_name'), [
            'Approval Requested: Archive', 'Approved: level Manager',
            'Approved: level CEO', 'Done: Archive'])
        self.assertEqual(history.mapped('user_id'),
                         self.requester | self.manager | self.ceo | self.requester)
        self.assertEqual(history[0].new_value, 'Waiting: level Manager')
        self.assertEqual(history[1].note, 'Fine for me')
        self.assertEqual(history[1].dyn_request_line_id, request.line_ids[0])
        self.assertEqual(set(history.mapped('dyn_request_id')), {request})
        self.assertEqual(set(history.mapped('res_name')), {'Big Co'})

    def test_rejection_and_cancel(self):
        self._click()
        request = self._request()
        request.with_user(self.manager).action_reject('Missing VAT number')
        history = self._history()
        self.assertEqual(history[-1].action_name, 'Rejected: level Manager')
        self.assertEqual(history[-1].note, 'Missing VAT number')
        self.assertEqual(history[-1].new_value, 'Rejected')

        self._click()
        self._request().with_user(self.requester).action_cancel()
        self.assertEqual(self._history()[-1].action_name, 'Approval Cancelled')

    def test_backfill_existing_approvals(self):
        self._click()
        request = self._request()
        request.with_user(self.manager).action_approve()
        self._history().unlink()  # as if the steps had never been logged

        Request = self.env['dynamic.approval.request']
        Request.search([])._history_backfill()
        self.assertEqual(self._history().mapped('action_name'),
                         ['Approval Requested: Archive', 'Approved: level Manager'])
        Request.search([])._history_backfill()  # no duplicates when run again
        self.assertEqual(len(self._history()), 2)
