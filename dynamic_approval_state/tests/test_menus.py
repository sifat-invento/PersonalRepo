from odoo.tests import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestApprovalMenus(TransactionCase):

    def test_single_app_menu_layout(self):
        root = self.env.ref('dynamic_approval_state.menu_dynamic_approval_root')
        self.assertEqual(root.child_id.sorted('sequence').mapped('name'),
                         ['Requests', 'Approval Rules', 'Delegations', 'History'])
        self.assertFalse(self.env['ir.ui.menu'].search(
            [('parent_id', '=', False), ('name', '=', 'Approval History')]))

    def test_menu_groups(self):
        manager = self.env.ref('dynamic_approval_state.group_dynamic_approval_manager')
        for xmlid in ('menu_dynamic_approval_rule', 'menu_dynamic_approval_delegation'):
            menu = self.env.ref(f'dynamic_approval_state.{xmlid}')
            self.assertEqual(menu.group_ids, manager)
        history = self.env.ref('dynamic_approval_state.menu_approval_history')
        self.assertEqual(history.group_ids,
                         self.env.ref('dynamic_approval_state.group_approval_history_auditor'))

    def test_requests_action_defaults_to_my_work(self):
        action = self.env['ir.actions.act_window']._for_xml_id(
            'dynamic_approval_state.action_dynamic_approval_request')
        self.assertIn("'search_default_filter_to_approve': 1", action['context'])
        self.assertIn("'search_default_filter_mine': 1", action['context'])

    def _menu_ids(self, user):
        return set(self.env['ir.ui.menu'].with_user(user).load_menus(False))

    def test_app_needs_administrator_and_access_manager(self):
        access = 'om_access_manager.group_access_manager'
        if not self.env.ref(access, raise_if_not_found=False):
            self.skipTest('om_access_manager is not installed')
        root = self.env.ref('dynamic_approval_state.menu_dynamic_approval_root')
        dyn = 'dynamic_approval_state.group_dynamic_approval_manager'
        for login, groups, expected in (('dam_internal', 'base.group_user', False),
                                        ('dam_system', 'base.group_system', False),
                                        ('dam_access', access, False),
                                        ('dam_dyn', f'base.group_user,{dyn}', False),
                                        ('dam_both', f'base.group_system,{access}', True)):
            user = new_test_user(self.env, login=login, groups=groups)
            self.assertEqual(root.id in self._menu_ids(user), expected, login)

    def test_both_roles_see_every_sub_menu_and_others_none(self):
        access = 'om_access_manager.group_access_manager'
        if not self.env.ref(access, raise_if_not_found=False):
            self.skipTest('om_access_manager is not installed')
        root = self.env.ref('dynamic_approval_state.menu_dynamic_approval_root')
        both = new_test_user(self.env, login='dam_all', groups=f'base.group_system,{access}')
        self.assertLessEqual(set(root.child_id.ids), self._menu_ids(both))
        admin_only = new_test_user(self.env, login='dam_admin_only', groups='base.group_system')
        self.assertFalse(set(root.child_id.ids) & self._menu_ids(admin_only))

    def test_menu_follows_role_change(self):
        access = self.env.ref('om_access_manager.group_access_manager', raise_if_not_found=False)
        if not access:
            self.skipTest('om_access_manager is not installed')
        root = self.env.ref('dynamic_approval_state.menu_dynamic_approval_root')
        user = new_test_user(self.env, login='dam_change', groups='base.group_system')
        self.assertNotIn(root.id, self._menu_ids(user))
        user.group_ids |= access
        self.assertIn(root.id, self._menu_ids(user))
        user.group_ids -= access
        self.assertNotIn(root.id, self._menu_ids(user))

    def test_administrator_keeps_rule_rights(self):
        self.assertIn(self.env.ref('dynamic_approval_state.group_dynamic_approval_manager'),
                      self.env.ref('base.group_system').implied_ids)
