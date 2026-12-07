import os
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install', 'bib', 'bib_smoke')
class TestInvoiceSyncSmoke(TransactionCase):

    def test_export_method_is_registered(self):
        self.assertIn('export_posted_invoices', dir(self.env['isl.invoice.sync.source']))

    def test_export_group_is_a_share_group(self):
        self.assertTrue(self.env.ref('isl_invoice_sync_source.group_invoice_sync_api').share)

    def test_no_generic_record_rules_for_the_export_group(self):
        group = self.env.ref('isl_invoice_sync_source.group_invoice_sync_api')
        self.assertFalse(self.env['ir.rule'].search([('groups', 'in', group.ids)]))

    def test_queue_views_load(self):
        views = self.env['isl.invoice.sync.queue'].get_views([(False, 'list'), (False, 'form')])
        self.assertIn('list', views['views'])
        self.assertIn('form', views['views'])

    def test_cron_workers_exist(self):
        for xmlid in ('isl_invoice_sync_source.cron_isl_invoice_sync_run',
                      'isl_invoice_sync_source.cron_isl_invoice_sync_purge_logs'):
            self.assertTrue(self.env.ref(xmlid).active)

    def test_cron_worker_is_wired_to_the_queue_entry_point(self):
        cron = self.env.ref('isl_invoice_sync_source.cron_isl_invoice_sync_run')
        self.assertEqual(cron.code, 'model._cron_sync_run()')
        self.assertEqual(cron.model_id.model, 'isl.invoice.sync.queue')

    def test_switch_is_off_by_default(self):
        self.assertFalse(self.env['isl.invoice.sync.queue']._sync_enabled())

    def test_invoice_sync_is_its_own_app_with_an_icon(self):
        root = self.env.ref('isl_invoice_sync_source.menu_isl_invoice_sync')
        self.assertFalse(root.parent_id)
        self.assertEqual(root.web_icon, 'isl_invoice_sync_source,static/description/icon.svg')
        self.assertTrue(root.web_icon_data)
        self.assertEqual(self.env.ref('isl_invoice_sync_source.menu_isl_invoice_sync_queue').parent_id, root)

    def test_sync_queue_opens_on_everything_not_done(self):
        action = self.env.ref('isl_invoice_sync_source.action_isl_invoice_sync_queue')
        self.assertIn("'search_default_not_done': 1", action.context)
        queue = self.env['isl.invoice.sync.queue']
        arch = queue.get_views([(False, 'search')])['views']['search']['arch']
        self.assertIn('name="not_done"', arch)

    def test_settings_link_to_the_guides_is_served(self):
        arch = self.env['res.config.settings'].get_views([(False, 'form')])['views']['form']['arch']
        self.assertIn('/isl_invoice_sync_source/static/doc/INVOICE_SYNC_USER_GUIDE.html', arch)
        self.assertIn('/isl_invoice_sync_source/static/doc/INVOICE_SYNC_TECHNICAL_REFERENCE.html', arch)
        static = os.path.join(os.path.dirname(__file__), '..', 'static', 'doc')
        self.assertTrue(os.path.exists(os.path.join(static, 'INVOICE_SYNC_USER_GUIDE.html')))
        self.assertTrue(os.path.exists(os.path.join(static, 'INVOICE_SYNC_TECHNICAL_REFERENCE.html')))
