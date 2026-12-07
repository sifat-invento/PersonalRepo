from odoo import models

APP_MENU = 'dynamic_approval_state.menu_dynamic_approval_root'
ACCESS_MANAGER_GROUP = 'om_access_manager.group_access_manager'


class IrUiMenu(models.Model):
    _inherit = 'ir.ui.menu'

    def _load_menus_blacklist(self):
        """The app needs Administrator (set on the menu) and Access Management / Manager.
        Menu groups only mean "any of", hence this check. Without om_access_manager
        installed, Administrator alone is enough."""
        result = super()._load_menus_blacklist()
        group = self.env.ref(ACCESS_MANAGER_GROUP, raise_if_not_found=False)
        if not group or group in self.env.user.all_group_ids:
            return result
        root = self.env.ref(APP_MENU, raise_if_not_found=False)
        if not root:
            return result
        return result + self.sudo().with_context(active_test=False).search(
            [('id', 'child_of', root.id)]).ids
