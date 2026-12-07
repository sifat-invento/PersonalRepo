from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.dynamic_approval_state.models.dynamic_approval_rule import UI_RECORD_MARKER


@tagged('post_install', '-at_install')
class TestApprovalHistory(TransactionCase):
    """Every stored field of a model under an active approval rule is always tracked."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['dynamic.approval.rule'].search([]).write({'active': False})
        cls.approver = new_test_user(cls.env, login='hist_approver', groups='base.group_user')
        cls.rule = cls.env['dynamic.approval.rule'].create({
            'name': 'Archive partner',
            'model_id': cls.env['ir.model']._get('res.partner').id,
            'method_name': 'action_archive',
            'button_label': 'Archive',
            'level_ids': [Command.create({'name': 'Head', 'user_ids': cls.approver.ids})],
        })
        cls.partner = cls.env['res.partner'].create({'name': 'History Test', 'type': 'contact'})
        cls.category = cls.env['res.partner.category'].create({'name': 'History Tag'})

    def _history(self, record=None):
        record = record or self.partner
        return self.env['approval.history'].search(
            [('res_model', '=', record._name), ('res_id', '=', record.id)], order='id')

    def _by_field(self, fname, record=None):
        return self._history(record).filtered(lambda h: h.field_id.name == fname)

    # ---------------------------------------------------------------- unit
    def test_char_change_logged_with_values(self):
        self.partner.name = 'Renamed'
        line = self._by_field('name')
        self.assertEqual(len(line), 1)
        self.assertEqual((line.old_value, line.new_value), ('History Test', 'Renamed'))
        self.assertEqual(line.user_id, self.env.user)
        self.assertEqual(line.res_name, self.partner.display_name)
        self.assertEqual(line.field_label, 'Name')
        self.assertEqual(line.action_name, 'Changed')

    def test_every_field_type_logged(self):
        self.partner.write({
            'type': 'invoice', 'is_company': True, 'color': 3, 'comment': 'Note',
            'user_id': self.approver.id, 'category_id': [Command.set(self.category.ids)],
        })
        logged = set(self._history().mapped('field_id.name'))
        self.assertLessEqual({'type', 'is_company', 'color', 'comment', 'user_id', 'category_id'},
                             logged)
        self.assertEqual(self._by_field('type').new_value, 'Invoice')
        self.assertEqual(self._by_field('is_company').new_value, 'Yes')
        self.assertEqual(self._by_field('user_id').new_value, self.approver.display_name)
        self.assertEqual(self._by_field('category_id').new_value, 'History Tag')

    def test_number_zero_is_shown(self):
        self.partner.color = 5
        self.partner.color = 0
        self.assertEqual(self._by_field('color')[-1:].new_value, '0')

    def test_unchanged_value_not_logged(self):
        self.partner.name = 'History Test'
        self.assertFalse(self._by_field('name'))

    def test_system_fields_not_logged(self):
        self.assertEqual(
            self.partner._approval_history_tracked_fields({
                'name': 'A', 'write_date': False, 'message_main_attachment_id': False,
                'activity_user_id': False, 'x_dyn_approval_state': 'x', 'not_a_field': 1}),
            ('name',))

    def test_amount_comes_from_rule_amount_field(self):
        self.rule.amount_field_path = 'partner_latitude'
        self.partner.write({'partner_latitude': 12.5})
        self.assertEqual(self._by_field('partner_latitude').amount, 12.5)

    # ---------------------------------------------------------------- integration
    def test_model_without_rule_not_tracked(self):
        self.category.name = 'Other'
        self.assertFalse(self._history(self.category))

    def test_archived_rule_stops_tracking(self):
        self.rule.active = False
        self.partner.name = 'Renamed'
        self.assertFalse(self._by_field('name'))

    def test_action_menu_entry_follows_rule(self):
        def actions():
            return self.env['ir.actions.server'].search([
                ('binding_model_id.model', '=', 'res.partner'),
                ('code', 'like', 'action_open_for_records')])
        self.assertEqual(len(actions()), 1)
        result = actions().with_context(active_model='res.partner', active_ids=self.partner.ids,
                                        active_id=self.partner.id).run()
        self.assertEqual(result['res_model'], 'approval.history')
        self.rule.unlink()
        self.assertFalse(actions())

    def test_user_without_read_on_target_still_logs(self):
        user = new_test_user(self.env, login='hist_writer',
                             groups='base.group_user,base.group_partner_manager')
        self.partner.with_user(user).write({'name': 'By User', 'user_id': self.approver.id})
        self.assertEqual(self._by_field('name').user_id, user)
        self.assertEqual(self._by_field('user_id').new_value, self.approver.display_name)
        with self.assertRaises(AccessError):
            self.env['approval.history'].with_user(user).create({
                'res_model': 'res.partner', 'res_id': self.partner.id})

    def test_held_change_logged_only_when_applied(self):
        self.env['dynamic.approval.rule'].create({
            'name': 'Watch VAT',
            'model_id': self.env['ir.model']._get('res.partner').id,
            'trigger': 'write',
            'watched_field_ids': [Command.set(
                [self.env['ir.model.fields']._get('res.partner', 'vat').id])],
            'level_ids': [Command.create({'name': 'Head', 'user_ids': self.approver.ids})],
        })
        requester = new_test_user(self.env, login='hist_requester',
                                  groups='base.group_user,base.group_partner_manager')
        self.partner.with_user(requester).with_context(
            **{UI_RECORD_MARKER: 'res.partner'}).write({'vat': 'BE0477472701', 'color': 7})
        self.assertFalse(self._by_field('vat'))
        self.assertTrue(self._by_field('color'))
        request = self.env['dynamic.approval.request'].search([
            ('res_model', '=', 'res.partner'), ('res_id', '=', self.partner.id)],
            order='id desc', limit=1)
        request.with_user(self.approver).action_approve()
        self.assertEqual(self._by_field('vat').new_value, 'BE0477472701')

    # ---------------------------------------------------------------- the rule itself
    def test_rule_every_field_tracked(self):
        self.rule.write({'name': 'Renamed Rule', 'button_label': 'Archive it'})
        self.assertEqual(self._by_field('name', self.rule).new_value, 'Renamed Rule')
        self.assertEqual(self._by_field('button_label', self.rule).new_value, 'Archive it')

    def test_rule_level_changes_tracked_and_shown_on_rule(self):
        other = new_test_user(self.env, login='hist_other', groups='base.group_user')
        level = self.rule.level_ids
        self.rule.write({'level_ids': [Command.update(level.id, {'user_ids': [Command.link(other.id)]})]})
        self.assertIn(other.display_name, self._by_field('user_ids', level).new_value)
        self.rule.write({'level_ids': [Command.create({'name': 'CEO', 'user_ids': other.ids})]})
        self.assertIn('CEO', self._by_field('level_ids', self.rule)[-1:].new_value)
        domain = self.rule.action_view_change_history()['domain']
        found = self.env['approval.history'].search(domain)
        self.assertLessEqual(self._by_field('user_ids', level) | self._by_field('level_ids', self.rule),
                             found)

    # ---------------------------------------------------------------- regression
    def test_tracking_rule_configuration_removed(self):
        for model in ('approval.history.rule', 'approval.history.rule.line'):
            self.assertNotIn(model, self.env)
            self.assertFalse(self.env['ir.model'].search([('model', '=', model)]))
        self.assertNotIn('rule_id', self.env['approval.history']._fields)
        for xmlid in ('menu_approval_history_rule', 'menu_dynamic_approval_config',
                      'action_approval_history_rule', 'view_approval_history_rule_form'):
            self.assertFalse(self.env.ref(f'dynamic_approval_state.{xmlid}',
                                          raise_if_not_found=False), xmlid)
