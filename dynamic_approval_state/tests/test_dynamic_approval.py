import json

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import HttpCase, TransactionCase, tagged


class DynamicApprovalCommon:

    @classmethod
    def _setup_approval(cls):
        cls.env['dynamic.approval.rule'].search([]).write({'active': False})  # the database's own rules
        group_internal = cls.env.ref('base.group_user')
        cls.requester = cls.env['res.users'].create({
            'name': 'Requester', 'login': 'dyn_requester', 'password': 'dyn_requester',
            'group_ids': [Command.set([group_internal.id,
                                       cls.env.ref('base.group_partner_manager').id])],
        })
        cls.approver_1 = cls.env['res.users'].create({
            'name': 'Approver One', 'login': 'dyn_approver_1',
            'group_ids': [Command.set([group_internal.id])],
        })
        cls.approver_2 = cls.env['res.users'].create({
            'name': 'Approver Two', 'login': 'dyn_approver_2',
            'group_ids': [Command.set([group_internal.id])],
        })
        cls.finance_group = cls.env['res.groups'].create({
            'name': 'Dyn Finance', 'user_ids': [Command.set(cls.approver_2.ids)],
        })
        cls.rule = cls.env['dynamic.approval.rule'].create({
            'name': 'Archive companies',
            'model_id': cls.env['ir.model']._get('res.partner').id,
            'method_name': 'action_archive',
            'button_label': 'Archive',
            'domain': "[('is_company', '=', True)]",
            'level_ids': [
                Command.create({'name': 'Manager', 'user_ids': cls.approver_1.ids}),
                Command.create({'name': 'Finance', 'group_ids': cls.finance_group.ids}),
            ],
        })
        cls.company_partner = cls.env['res.partner'].create(
            {'name': 'Big Co', 'is_company': True})
        cls.person = cls.env['res.partner'].create({'name': 'Someone'})


@tagged('post_install', '-at_install')
class TestDynamicApproval(DynamicApprovalCommon, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_approval()

    def _click(self, partner, user=None):
        Rule = self.env['dynamic.approval.rule'].with_user(user or self.requester)
        return Rule._approval_check('res.partner', 'action_archive', partner.ids, {})

    def _request(self, partner):
        return self.env['dynamic.approval.request'].search(
            [('res_model', '=', 'res.partner'), ('res_id', '=', partner.id)], limit=1)

    def test_matching_document_creates_request(self):
        allowed, approved, notification = self._click(self.company_partner)
        self.assertFalse(allowed)
        self.assertEqual(notification['tag'], 'display_notification')
        request = self._request(self.company_partner)
        self.assertEqual(request.state, 'pending')
        self.assertEqual(request.requested_by, self.requester)
        self.assertEqual(request.current_approver_ids, self.approver_1)
        self.assertTrue(request.activity_ids.filtered(lambda a: a.user_id == self.approver_1))
        self.assertTrue(self.company_partner.active)

    def test_non_matching_document_runs_normally(self):
        allowed, approved, notification = self._click(self.person)
        self.assertEqual(allowed, self.person.ids)
        self.assertIsNone(notification)
        self.assertFalse(self._request(self.person))

    def test_click_while_pending_is_refused(self):
        self._click(self.company_partner)
        with self.assertRaises(UserError):
            self._click(self.company_partner)

    def test_multi_level_approval(self):
        self._click(self.company_partner)
        request = self._request(self.company_partner)

        with self.assertRaises(UserError):
            request.with_user(self.approver_2).action_approve()
        request.with_user(self.approver_1).action_approve()
        self.assertEqual(request.state, 'pending')
        self.assertEqual(request.current_approver_ids, self.approver_2)

        request.with_user(self.approver_2).action_approve()
        self.assertEqual(request.state, 'approved')
        self.assertEqual(request.line_ids.mapped('user_id'), self.approver_1 | self.approver_2)

        allowed, approved, notification = self._click(self.company_partner)
        self.assertEqual(allowed, self.company_partner.ids)
        self.assertEqual(approved, request)
        approved._mark_done()
        self.assertEqual(request.state, 'done')

    def test_reject_then_request_again(self):
        self._click(self.company_partner)
        request = self._request(self.company_partner)
        wizard = self.env['dynamic.approval.reject.wizard'].with_user(self.approver_1).create(
            {'request_ids': request.ids, 'reason': 'Still has open invoices'})
        wizard.action_reject()
        self.assertEqual(request.state, 'rejected')
        self.assertEqual(request.reject_reason, 'Still has open invoices')

        self._click(self.company_partner)
        new_request = self._request(self.company_partner)
        self.assertNotEqual(new_request, request)
        self.assertEqual(new_request.state, 'pending')

    def test_auto_execute(self):
        self.rule.auto_execute = True
        self._click(self.company_partner)
        request = self._request(self.company_partner)
        request.with_user(self.approver_1).action_approve()
        request.with_user(self.approver_2).action_approve()
        self.assertEqual(request.state, 'done')
        self.assertFalse(self.company_partner.active)

    def test_bypass_group(self):
        self.rule.bypass_group_ids = self.env.ref('base.group_partner_manager')
        allowed, approved, notification = self._click(self.company_partner)
        self.assertEqual(allowed, self.company_partner.ids)

    def test_self_approval_excluded(self):
        self.rule.level_ids[0].user_ids = self.requester
        with self.assertRaises(UserError):
            self._click(self.company_partner)

    def test_direct_rpc_call_is_refused_until_approved(self):
        Rule = self.env['dynamic.approval.rule'].with_user(self.requester)
        with self.assertRaises(UserError):
            Rule._approval_check_strict('res.partner', 'action_archive',
                                        self.company_partner.ids, {})

    def test_document_fields_and_form(self):
        Partner = self.env['res.partner']
        self.assertIn('x_dyn_approval_state', Partner._fields)
        self._click(self.company_partner)
        partner = self.company_partner.with_user(self.approver_1)
        self.assertEqual(partner.x_dyn_approval_state, 'pending')
        self.assertTrue(partner.x_dyn_approval_can_approve)
        self.assertIn('Approver One', partner.x_dyn_approval_info)
        # each web request starts with an empty cache; emulate another user's request
        self.env.invalidate_all()
        self.assertFalse(self.company_partner.with_user(self.approver_2)
                         .x_dyn_approval_can_approve)
        arch = Partner.get_view(view_type='form')['arch']
        self.assertIn('x_dyn_approval_can_approve', arch)

        self.env['dynamic.approval.request'].with_user(self.approver_1) \
            .action_approve_documents(partner)
        self.assertEqual(self._request(self.company_partner).current_approver_ids,
                         self.approver_2)

    def test_approval_steps_status_bar(self):
        partner = self.company_partner
        steps = json.loads(partner.x_dyn_approval_steps)
        self.assertEqual([(s['name'], s['state']) for s in steps],
                         [('Manager', 'waiting'), ('Finance', 'waiting')])
        self.assertFalse(self.person.x_dyn_approval_steps)

        self._click(partner)
        request = self._request(partner)
        request.with_user(self.approver_1).action_approve()
        self.env.invalidate_all()
        steps = json.loads(partner.x_dyn_approval_steps)
        self.assertEqual([(s['name'], s['state']) for s in steps],
                         [('Manager', 'approved'), ('Finance', 'pending')])
        self.assertIn('Approver One', steps[0]['title'])

        arch = self.env['res.partner'].get_view(view_type='form')['arch']
        self.assertIn('widget="dyn_approval_steps"', arch)

    def test_approval_history_tab(self):
        partner = self.company_partner
        self.assertFalse(partner.x_dyn_approval_history_ids)

        self._click(partner)
        first = self._request(partner)
        self.env['dynamic.approval.reject.wizard'].with_user(self.approver_1).create(
            {'request_ids': first.ids, 'reason': 'Missing VAT number'}).action_reject()
        self._click(partner)
        second = self._request(partner)
        second.with_user(self.approver_1).action_approve()

        self.env.invalidate_all()
        # a user who can open the partner but is neither requester nor approver
        reader = self.env['res.users'].create({
            'name': 'Reader', 'login': 'dyn_reader',
            'group_ids': [Command.set(self.env.ref('base.group_user').ids)]})
        history = partner.with_user(reader).x_dyn_approval_history_ids
        self.assertEqual(history.mapped('request_id'), second | first)  # newest first
        self.assertEqual(
            [(line.name, line.state, line.user_id.name, line.note) for line in history],
            [('Manager', 'approved', 'Approver One', False),
             ('Finance', 'pending', False, False),
             ('Manager', 'rejected', 'Approver One', 'Missing VAT number'),
             ('Finance', 'waiting', False, False)])
        self.assertEqual(history[0].requested_by, self.requester)
        self.assertEqual(history[2].request_state, 'rejected')

        arch = self.env['res.partner'].with_user(reader).get_view(view_type='form')['arch']
        self.assertIn('name="dyn_approval_history"', arch)

    def test_approver_without_write_access_uses_form_button(self):
        """The Approve button on the form must work for approvers who can only read
        the document (Odoo requires write access for server actions without groups)."""
        self._click(self.company_partner)
        self.assertFalse(self.company_partner.with_user(self.approver_1)
                         .has_access('write'))
        action = self.env['ir.actions.server'].search([
            ('model_id.model', '=', 'res.partner'),
            ('code', 'like', 'action_approve_documents')])
        action.with_user(self.approver_1).with_context(
            active_model='res.partner', active_id=self.company_partner.id,
            active_ids=self.company_partner.ids).run()
        self.assertEqual(self._request(self.company_partner).current_approver_ids,
                         self.approver_2)

    def test_archiving_last_rule_removes_form_changes(self):
        self.rule.active = False
        self.assertNotIn('x_dyn_approval_state', self.env['res.partner']._fields)
        self.assertFalse(self.env['ir.ui.view'].search(
            [('name', '=', 'dynamic.approval.state.res.partner')]))
        allowed, approved, notification = self._click(self.company_partner)
        self.assertEqual(allowed, self.company_partner.ids)

        # The test rollback does not reload the registry: put the fields back.
        self.rule.active = True
        self.assertIn('x_dyn_approval_state', self.env['res.partner']._fields)

    def test_invalid_method(self):
        with self.assertRaises(Exception):
            self.env['dynamic.approval.rule'].create({
                'name': 'Bad', 'model_id': self.env['ir.model']._get('res.partner').id,
                'method_name': '_private_thing',
                'level_ids': [Command.create({'name': 'L1', 'user_ids': self.approver_1.ids})],
            })


@tagged('post_install', '-at_install')
class TestDynamicApprovalButton(DynamicApprovalCommon, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_approval()

    def _call(self, route):
        return self.make_jsonrpc_request(route, {
            'model': 'res.partner', 'method': 'action_archive',
            'args': [self.company_partner.ids], 'kwargs': {},
        })

    def test_button_click_requests_approval(self):
        self.authenticate('dyn_requester', 'dyn_requester')
        result = self._call('/web/dataset/call_button')
        self.assertEqual(result['tag'], 'display_notification')
        self.assertTrue(self.company_partner.active)

    def test_code_call_keeps_standard_flow(self):
        """Odoo's own flows call the method from code: no approval is involved."""
        self.company_partner.with_user(self.requester).action_archive()
        self.assertFalse(self.company_partner.active)
        self.assertFalse(self.env['dynamic.approval.request'].search(
            [('res_model', '=', 'res.partner'), ('res_id', '=', self.company_partner.id)]))

    def test_other_button_untouched(self):
        self.authenticate('dyn_requester', 'dyn_requester')
        self.company_partner.active = False
        self.make_jsonrpc_request('/web/dataset/call_button', {
            'model': 'res.partner', 'method': 'action_unarchive',
            'args': [self.company_partner.ids], 'kwargs': {},
        })
        self.assertTrue(self.company_partner.active)
