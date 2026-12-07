from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged

from odoo.addons.dynamic_approval_state.models.dynamic_approval_rule import UI_RECORD_MARKER


class RecordApprovalCommon:
    """Master data: new records archived until approved, changes of listed fields held
    until approved. Clicks of the web client carry UI_RECORD_MARKER."""

    @classmethod
    def _setup_records(cls):
        cls.requester = new_test_user(cls.env, login='rec_requester',
                                      groups='base.group_user,base.group_partner_manager')
        cls.head_fa = new_test_user(cls.env, login='rec_head_fa', groups='base.group_user')
        cls.Rule = cls.env['dynamic.approval.rule']
        cls.Partner = cls.env['res.partner'].with_user(cls.requester)
        cls.ui = cls.Partner.with_context(**{UI_RECORD_MARKER: 'res.partner'})
        partner_model = cls.env['ir.model']._get('res.partner')
        cls.create_rule = cls.Rule.create({
            'name': 'Vendor Master: new', 'model_id': partner_model.id, 'trigger': 'create',
            'domain': "[('is_company', '=', True)]",
            'level_ids': [Command.create({'name': 'Head of F&A', 'user_ids': cls.head_fa.ids})],
        })
        cls.write_rule = cls.Rule.create({
            'name': 'Vendor Master: change', 'model_id': partner_model.id, 'trigger': 'write',
            'domain': "[('is_company', '=', True)]",
            'watched_field_ids': [Command.set([
                cls.env['ir.model.fields']._get('res.partner', 'vat').id,
                cls.env['ir.model.fields']._get('res.partner', 'category_id').id])],
            'level_ids': [Command.create({'name': 'Head of F&A', 'user_ids': cls.head_fa.ids})],
        })

    def _request(self, record, method):
        return self.env['dynamic.approval.request'].search([
            ('res_model', '=', record._name), ('res_id', '=', record.id),
            ('method_name', '=', method)], order='id desc', limit=1)


@tagged('post_install', '-at_install', 'dyn_approval', 'dyn_approval_unit')
class TestRecordCreateApproval(RecordApprovalCommon, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['dynamic.approval.rule'].search([]).write({'active': False})  # the database's own rules
        cls._setup_records()

    def test_new_record_archived_until_approved(self):
        vendor = self.ui.create({'name': 'New Vendor', 'is_company': True})
        self.assertFalse(vendor.active)
        request = self._request(vendor, '_dyn_create')
        self.assertEqual(request.state, 'pending')
        self.assertEqual(request.current_approver_ids, self.head_fa)
        request.with_user(self.head_fa).action_approve()
        self.assertTrue(vendor.active)
        self.assertEqual(request.state, 'done')

    def test_rejected_record_stays_archived(self):
        vendor = self.ui.create({'name': 'Rejected Vendor', 'is_company': True})
        self._request(vendor, '_dyn_create').with_user(self.head_fa).action_reject('No TIN')
        self.assertFalse(vendor.active)

    def test_unarchive_while_pending_refused(self):
        vendor = self.ui.create({'name': 'Impatient Vendor', 'is_company': True})
        with self.assertRaisesRegex(UserError, 'waiting for approval'):
            self.ui.browse(vendor.id).action_unarchive()
        self.assertFalse(vendor.active)

    def test_unarchive_after_rejection_asks_again(self):
        vendor = self.ui.create({'name': 'Fixed Vendor', 'is_company': True})
        first = self._request(vendor, '_dyn_create')
        first.with_user(self.head_fa).action_reject('No TIN')
        self.ui.browse(vendor.id).action_unarchive()
        self.assertFalse(vendor.active)
        second = self._request(vendor, '_dyn_create')
        self.assertNotEqual(second, first)
        self.assertEqual(second.state, 'pending')

    def test_record_outside_domain_is_free(self):
        person = self.ui.create({'name': 'Just a contact'})
        self.assertTrue(person.active)
        self.assertFalse(self._request(person, '_dyn_create'))

    def test_code_created_record_free_without_switch(self):
        vendor = self.Partner.create({'name': 'Created by code', 'is_company': True})
        self.assertTrue(vendor.active)

    def test_code_created_record_held_with_switch(self):
        self.create_rule.check_code_calls = True
        vendor = self.Partner.create({'name': 'Imported vendor', 'is_company': True})
        self.assertFalse(vendor.active)
        self.assertTrue(self._request(vendor, '_dyn_create'))

    def test_nested_records_not_held(self):
        """Contacts saved inside the vendor form are part of the vendor's approval."""
        vendor = self.ui.create({'name': 'Parent Vendor', 'is_company': True, 'child_ids': [
            Command.create({'name': 'Child Co', 'is_company': True})]})
        self.assertFalse(vendor.active)
        self.assertFalse(self._request(vendor.with_context(active_test=False).child_ids,
                                       '_dyn_create'))

    def test_bypass_group_creates_active(self):
        self.create_rule.bypass_group_ids = self.env.ref('base.group_partner_manager')
        vendor = self.ui.create({'name': 'Trusted', 'is_company': True})
        self.assertTrue(vendor.active)

    def test_create_trigger_needs_active_field(self):
        self.assertNotIn('active', self.env['res.country']._fields)
        with self.assertRaises(ValidationError):
            self.Rule.create({
                'name': 'No active', 'trigger': 'create',
                'model_id': self.env['ir.model']._get('res.country').id,
                'level_ids': [Command.create({'name': 'X', 'user_ids': self.head_fa.ids})],
            })

    def test_write_trigger_needs_fields(self):
        with self.assertRaises(ValidationError):
            self.Rule.create({
                'name': 'No fields', 'trigger': 'write',
                'model_id': self.env['ir.model']._get('res.partner').id,
                'level_ids': [Command.create({'name': 'X', 'user_ids': self.head_fa.ids})],
            })

    def test_empty_label_gets_default(self):
        """Regression (UAT-DA-02): the form sends an empty label; users saw '_dyn_write'."""
        rule = self.Rule.create({
            'name': 'Label', 'model_id': self.env['ir.model']._get('res.partner').id,
            'trigger': 'create', 'button_label': False,
            'level_ids': [Command.create({'name': 'X', 'user_ids': self.head_fa.ids})]})
        self.assertEqual(rule.button_label, 'New Record')

    def test_record_rules_not_shown_as_button_steps(self):
        vendor = self.Partner.create({'name': 'Approved vendor', 'is_company': True})
        self.assertFalse(self.Rule._match_rule(vendor))


@tagged('post_install', '-at_install', 'dyn_approval', 'dyn_approval_unit')
class TestRecordWriteApproval(RecordApprovalCommon, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['dynamic.approval.rule'].search([]).write({'active': False})  # the database's own rules
        cls._setup_records()
        cls.vendor = cls.env['res.partner'].create(
            {'name': 'Approved Vendor', 'is_company': True, 'vat': 'OLD-1'})
        cls.tag = cls.env['res.partner.category'].create({'name': 'Rubber'})

    def test_watched_change_held_other_fields_saved(self):
        self.ui.browse(self.vendor.id).write({'vat': 'NEW-2', 'phone': '0171'})
        self.assertEqual(self.vendor.vat, 'OLD-1')
        self.assertEqual(self.vendor.phone, '0171')
        request = self._request(self.vendor, '_dyn_write')
        self.assertEqual(request.state, 'pending')
        self.assertIn('NEW-2', request.change_summary)

    def test_approved_change_applied(self):
        self.ui.browse(self.vendor.id).write({'vat': 'NEW-2',
                                              'category_id': [Command.link(self.tag.id)]})
        request = self._request(self.vendor, '_dyn_write')
        request.with_user(self.head_fa).action_approve()
        self.assertEqual(self.vendor.vat, 'NEW-2')
        self.assertEqual(self.vendor.category_id, self.tag)
        self.assertEqual(request.state, 'done')

    def test_rejected_change_discarded(self):
        self.ui.browse(self.vendor.id).write({'vat': 'NEW-2'})
        self._request(self.vendor, '_dyn_write').with_user(self.head_fa).action_reject('No')
        self.assertEqual(self.vendor.vat, 'OLD-1')
        # a new change can be asked after the rejection
        self.ui.browse(self.vendor.id).write({'vat': 'NEW-3'})
        self.assertEqual(self._request(self.vendor, '_dyn_write').state, 'pending')

    def test_second_change_refused_while_pending(self):
        self.ui.browse(self.vendor.id).write({'vat': 'NEW-2'})
        with self.assertRaisesRegex(UserError, 'waiting for approval'):
            self.ui.browse(self.vendor.id).write({'vat': 'NEW-3'})

    def test_unwatched_change_free(self):
        self.ui.browse(self.vendor.id).write({'phone': '0181'})
        self.assertEqual(self.vendor.phone, '0181')
        self.assertFalse(self._request(self.vendor, '_dyn_write'))

    def test_same_value_not_held(self):
        self.ui.browse(self.vendor.id).write({'vat': 'OLD-1'})
        self.assertFalse(self._request(self.vendor, '_dyn_write'))

    def test_code_change_free_without_switch(self):
        self.Partner.browse(self.vendor.id).write({'vat': 'CODE-1'})
        self.assertEqual(self.vendor.vat, 'CODE-1')

    def test_record_waiting_creation_edited_freely(self):
        """Before its first approval the record is a draft: no change approval."""
        vendor = self.ui.create({'name': 'Draft Vendor', 'is_company': True})
        self.ui.browse(vendor.id).write({'vat': 'FIRST'})
        self.assertEqual(vendor.vat, 'FIRST')
        self.assertFalse(self._request(vendor, '_dyn_write'))

    def test_multi_record_write(self):
        other = self.env['res.partner'].create({'name': 'Other', 'is_company': True})
        person = self.env['res.partner'].create({'name': 'Person'})
        self.ui.browse((self.vendor | other | person).ids).write({'vat': 'BULK'})
        self.assertEqual(person.vat, 'BULK')
        self.assertEqual(self.vendor.vat, 'OLD-1')
        self.assertEqual(other.vat, False)
        self.assertTrue(self._request(other, '_dyn_write'))


@tagged('post_install', '-at_install', 'dyn_approval', 'dyn_approval_integration')
class TestMasterDataZess(TransactionCase):
    """BOM master: Head of Technical approves new BOMs and changes of components."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['dynamic.approval.rule'].search([]).write({'active': False})  # the database's own rules
        if 'mrp.bom' not in cls.env:
            return
        cls.head_tech = new_test_user(cls.env, login='rec_head_tech', groups='base.group_user')
        cls.engineer = new_test_user(cls.env, login='rec_engineer',
                                     groups='base.group_user,mrp.group_mrp_manager')
        bom_model = cls.env['ir.model']._get('mrp.bom')
        level = [Command.create({'name': 'Head of Technical', 'user_ids': cls.head_tech.ids})]
        cls.env['dynamic.approval.rule'].create({
            'name': 'BOM: new', 'model_id': bom_model.id, 'trigger': 'create',
            'level_ids': level})
        cls.env['dynamic.approval.rule'].create({
            'name': 'BOM: change', 'model_id': bom_model.id, 'trigger': 'write',
            'watched_field_ids': [Command.set(
                cls.env['ir.model.fields']._get('mrp.bom', 'bom_line_ids').ids)],
            'level_ids': level})
        cls.tyre = cls.env['product.product'].create({'name': 'Tyre 3.00-17', 'type': 'consu'})
        cls.rubber = cls.env['product.product'].create({'name': 'Rubber', 'type': 'consu'})
        cls.carbon = cls.env['product.product'].create({'name': 'Carbon', 'type': 'consu'})

    def setUp(self):
        super().setUp()
        if 'mrp.bom' not in self.env:
            self.skipTest('mrp is not installed')

    def _approve(self, record, method):
        self.env['dynamic.approval.request'].search([
            ('res_model', '=', record._name), ('res_id', '=', record.id),
            ('method_name', '=', method), ('state', '=', 'pending')]
        ).with_user(self.head_tech).action_approve()

    def test_bom_flow(self):
        Bom = self.env['mrp.bom'].with_user(self.engineer).with_context(
            **{UI_RECORD_MARKER: 'mrp.bom'})
        bom = Bom.create({
            'product_tmpl_id': self.tyre.product_tmpl_id.id, 'product_qty': 1,
            'bom_line_ids': [Command.create({'product_id': self.rubber.id,
                                             'product_qty': 2})]})
        self.assertFalse(bom.active)
        self.assertFalse(self.env['mrp.bom']._bom_find(self.tyre)[self.tyre])
        self._approve(bom, '_dyn_create')
        self.assertTrue(bom.active)
        self.assertEqual(self.env['mrp.bom']._bom_find(self.tyre)[self.tyre], bom)

        Bom.browse(bom.id).write({'bom_line_ids': [
            Command.create({'product_id': self.carbon.id, 'product_qty': 1})]})
        self.assertEqual(bom.bom_line_ids.product_id, self.rubber)
        self._approve(bom, '_dyn_write')
        self.assertEqual(bom.bom_line_ids.product_id, self.rubber | self.carbon)


@tagged('post_install', '-at_install', 'dyn_approval', 'dyn_approval_integration')
class TestRecordApprovalWebClient(HttpCase):
    """Form saves through the web client controller are checked; nothing else is."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['dynamic.approval.rule'].search([]).write({'active': False})  # the database's own rules
        cls.requester = new_test_user(cls.env, login='rec_web', password='rec_web_pass',
                                      groups='base.group_user,base.group_partner_manager')
        cls.approver = new_test_user(cls.env, login='rec_web_fa', groups='base.group_user')
        partner_model = cls.env['ir.model']._get('res.partner')
        level = [Command.create({'name': 'Head of F&A', 'user_ids': cls.approver.ids})]
        cls.env['dynamic.approval.rule'].create({
            'name': 'Vendor: new', 'model_id': partner_model.id, 'trigger': 'create',
            'domain': "[('is_company', '=', True)]", 'level_ids': level})
        cls.env['dynamic.approval.rule'].create({
            'name': 'Vendor: change', 'model_id': partner_model.id, 'trigger': 'write',
            'domain': "[('is_company', '=', True)]", 'level_ids': level,
            'watched_field_ids': [Command.set(
                cls.env['ir.model.fields']._get('res.partner', 'vat').ids)]})

    def _web_save(self, ids, vals):
        return self.make_jsonrpc_request('/web/dataset/call_kw/res.partner/web_save', {
            'model': 'res.partner', 'method': 'web_save', 'args': [ids, vals],
            'kwargs': {'specification': {'active': {}, 'vat': {}}, 'context': {}},
        })

    def test_form_save_holds_new_vendor_and_change(self):
        self.authenticate('rec_web', 'rec_web_pass')
        result = self._web_save([], {'name': 'Web Vendor', 'is_company': True})
        vendor = self.env['res.partner'].with_context(active_test=False).browse(result[0]['id'])
        self.assertFalse(vendor.active)
        self.env['dynamic.approval.request'].search(
            [('res_model', '=', 'res.partner'), ('res_id', '=', vendor.id)]
        ).with_user(self.approver).action_approve()
        self.assertTrue(vendor.active)
        self._web_save(vendor.ids, {'vat': 'BIN-123'})
        self.assertFalse(vendor.vat)


@tagged('post_install', '-at_install', 'dyn_approval', 'dyn_approval_regression')
class TestApprovalManagerRole(TransactionCase):
    """Regression (browser UAT UAT-DA-01): the Approval Manager role, without Odoo
    administration rights, could not pick the model of a rule (no read on ir.model)."""

    def test_approval_manager_configures_rule(self):
        manager = new_test_user(
            self.env, login='rec_rule_admin',
            groups='base.group_user,dynamic_approval_state.group_dynamic_approval_manager')
        Model = self.env['ir.model'].with_user(manager)
        self.assertTrue(Model.name_search('Contact'))
        self.assertTrue(self.env['ir.model.fields'].with_user(manager).name_search('Tax ID'))
        rule = self.env['dynamic.approval.rule'].with_user(manager).create({
            'name': 'Vendor change', 'model_id': self.env['ir.model']._get('res.partner').id,
            'trigger': 'write',
            'watched_field_ids': [Command.set(
                self.env['ir.model.fields']._get('res.partner', 'vat').ids)],
            'level_ids': [Command.create({'name': 'F&A', 'user_ids': manager.ids})],
        })
        self.assertTrue(rule.exists())
