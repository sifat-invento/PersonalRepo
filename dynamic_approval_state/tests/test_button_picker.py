from odoo.tests import Form, TransactionCase, tagged

ARCH = """
<form>
    <header>
        <button name="action_confirm" type="object" string="Confirm"/>
        <button name="button_confirm" type="object" string="Confirm"/>
        <button name="action_cancel" type="object" string="Cancel"/>
        <button name="action_cancel" type="object" string="Cancel"/>
        <button name="action_draft" type="object" string="Reset"/>
        <button name="action_draft" type="object" string="Set to Draft"/>
        <button name="%(some.action)d" type="action" string="Open Wizard"/>
    </header>
    <div class="oe_button_box">
        <button name="action_view_lines" type="object" class="oe_stat_button"/>
    </div>
</form>
"""


@tagged('post_install', '-at_install', 'dyn_approval', 'dyn_approval_unit')
class TestButtonChoicesParser(TransactionCase):
    """Buttons offered on the rule form are read from the model's form view."""

    def test_object_buttons_with_label_and_method(self):
        choices = self.env['dynamic.approval.rule']._extract_button_choices(ARCH)
        self.assertEqual(choices, [
            {'method': 'action_confirm', 'label': 'Confirm'},
            {'method': 'button_confirm', 'label': 'Confirm'},
            {'method': 'action_cancel', 'label': 'Cancel'},
            {'method': 'action_draft', 'label': 'Reset'},
            {'method': 'action_draft', 'label': 'Set to Draft'},
            {'method': 'action_view_lines', 'label': 'action_view_lines'},
        ])

    def test_action_buttons_are_ignored(self):
        choices = self.env['dynamic.approval.rule']._extract_button_choices(ARCH)
        self.assertNotIn('Open Wizard', [c['label'] for c in choices])

    def test_invalid_arch_gives_no_choices(self):
        self.assertEqual(self.env['dynamic.approval.rule']._extract_button_choices('<form'), [])


@tagged('post_install', '-at_install', 'dyn_approval', 'dyn_approval_unit')
class TestButtonPickerForm(TransactionCase):
    """Choosing a label fills the method when the label has only one method."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['dynamic.approval.rule'].search([]).write({'active': False})
        cls.partner_model = cls.env['ir.model']._get('res.partner')
        cls.cron_model = cls.env['ir.model']._get('ir.cron')

    def _patch_choices(self, choices):
        Rule = type(self.env['dynamic.approval.rule'])
        original = Rule._get_button_choices

        def fake(rule_self, model_name):
            return choices
        Rule._get_button_choices = fake
        self.addCleanup(setattr, Rule, '_get_button_choices', original)

    def test_choices_follow_selected_model(self):
        with Form(self.env['dynamic.approval.rule']) as form:
            form.name = 'Cron rule'
            form.model_id = self.cron_model
            methods = [c['method'] for c in form.button_choices]
            self.assertIn('method_direct_trigger', methods)
            form.button_label = 'Run Manually'
            self.assertEqual(form.method_name, 'method_direct_trigger')
            with form.level_ids.new() as level:
                level.name = 'Admin'
                level.user_ids.add(self.env.ref('base.user_admin'))
        # stored values are unchanged plain text: matching logic does not change
        rule = form.record
        self.assertEqual((rule.method_name, rule.button_label),
                         ('method_direct_trigger', 'Run Manually'))

    def test_label_with_one_method_fills_method(self):
        self._patch_choices([
            {'method': 'action_cancel', 'label': 'Cancel'},
            {'method': 'action_confirm', 'label': 'Confirm'},
        ])
        with Form(self.env['dynamic.approval.rule']) as form:
            form.name = 'One method'
            form.model_id = self.partner_model
            form.button_label = 'Cancel'
            self.assertEqual(form.method_name, 'action_cancel')
            form.button_label = 'Confirm'
            self.assertEqual(form.method_name, 'action_confirm')
            form.method_name = 'action_archive'  # keep the form saveable
            with form.level_ids.new() as level:
                level.name = 'Admin'
                level.user_ids.add(self.env.ref('base.user_admin'))

    def test_label_with_two_methods_lets_user_choose(self):
        self._patch_choices([
            {'method': 'action_confirm', 'label': 'Confirm'},
            {'method': 'button_confirm', 'label': 'Confirm'},
            {'method': 'action_cancel', 'label': 'Cancel'},
        ])
        with Form(self.env['dynamic.approval.rule']) as form:
            form.name = 'Two methods'
            form.model_id = self.partner_model
            form.button_label = 'Cancel'
            self.assertEqual(form.method_name, 'action_cancel')
            # several methods: the previous one does not fit, user must choose
            form.button_label = 'Confirm'
            self.assertFalse(form.method_name)
            form.method_name = 'button_confirm'
            # choosing the same label again keeps the user's choice
            form.button_label = 'Confirm'
            self.assertEqual(form.method_name, 'button_confirm')
            form.method_name = 'action_archive'
            with form.level_ids.new() as level:
                level.name = 'Admin'
                level.user_ids.add(self.env.ref('base.user_admin'))

    def test_label_not_on_form_keeps_typed_method(self):
        self._patch_choices([{'method': 'action_confirm', 'label': 'Confirm'}])
        with Form(self.env['dynamic.approval.rule']) as form:
            form.name = 'Manual'
            form.model_id = self.partner_model
            form.method_name = 'action_archive'
            form.button_label = 'Archive'
            self.assertEqual(form.method_name, 'action_archive')
            with form.level_ids.new() as level:
                level.name = 'Admin'
                level.user_ids.add(self.env.ref('base.user_admin'))


@tagged('post_install', '-at_install', 'dyn_approval', 'dyn_approval_smoke')
class TestButtonPickerSmoke(TransactionCase):

    def test_rule_form_uses_button_pickers(self):
        arch = self.env['dynamic.approval.rule'].get_view(
            self.env.ref('dynamic_approval_state.view_dynamic_approval_rule_form').id, 'form')['arch']
        self.assertIn('widget="dyn_button_select"', arch)
        self.assertIn('name="button_choices"', arch)
        self.assertNotIn('Buttons found on the form of this model', arch)

    def test_existing_rule_choices_include_its_buttons(self):
        rule = self.env['dynamic.approval.rule'].new({
            'model_id': self.env['ir.model']._get('ir.cron').id})
        self.assertIn({'method': 'method_direct_trigger', 'label': 'Run Manually'}, rule.button_choices)
