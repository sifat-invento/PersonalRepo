from unittest.mock import patch

from odoo.tests import TransactionCase, tagged

from odoo.addons.isl_bib_brd_report_base.models import ir_ui_menu

MODULE = 'isl_bib_brd_report_base'


@tagged('post_install', '-at_install', 'bib', 'bib_unit')
class TestBrdApp(TransactionCase):
    """Numbered BRD shortcuts follow the department report modules that are installed."""

    def _numbered(self, section):
        return self.env.ref(f'{MODULE}.{section}').child_id

    def test_numbered_menus_for_installed_modules(self):
        Menu = self.env['ir.ui.menu']
        Menu._isl_brd_sync_menus()
        for section, (marker, _groups) in ir_ui_menu.SECTIONS.items():
            expected = [r for r in ir_ui_menu.REPORTS if r[1] == section]
            menus = self._numbered(section)
            if self.env.ref(marker, raise_if_not_found=False):
                self.assertEqual(len(menus), len(expected), section)
                for menu in menus:
                    self.assertTrue(menu.name[:2].isdigit(), menu.name)
                    self.assertTrue(menu.action.exists(), menu.name)
            else:
                self.assertFalse(menus, section)

    def test_section_removed_when_module_missing_and_back(self):
        Menu = self.env['ir.ui.menu']
        Menu._isl_brd_sync_menus()
        section = next((s for s, (marker, _g) in ir_ui_menu.SECTIONS.items()
                        if self.env.ref(marker, raise_if_not_found=False)), None)
        if not section:
            self.skipTest("no department report module installed")
        sections = dict(ir_ui_menu.SECTIONS)
        sections[section] = ('no_module.no_record', sections[section][1])
        with patch.object(ir_ui_menu, 'SECTIONS', sections):
            Menu._isl_brd_sync_menus()  # as after the department module is uninstalled
        self.assertFalse(self._numbered(section))
        Menu._isl_brd_sync_menus()  # installed again
        self.assertTrue(self._numbered(section))
