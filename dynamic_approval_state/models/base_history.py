from odoo import models
from odoo.models import MAGIC_COLUMNS

UNTRACKED_PREFIXES = ('message_', 'activity_', 'x_dyn_approval_')
ALWAYS_TRACKED_MODELS = ('dynamic.approval.rule', 'dynamic.approval.level')


class Base(models.AbstractModel):
    _inherit = 'base'

    def write(self, vals):
        tracked = self._approval_history_tracked_fields(vals)
        if not tracked:
            return super().write(vals)
        old_values = {record.id: {fname: record[fname] for fname in tracked}
                      for record in self.sudo()}
        res = super().write(vals)
        self.env['approval.history']._log_changes(self, tracked, old_values)
        return res

    def _approval_history_tracked_fields(self, vals):
        """Every stored field in ``vals``, on the approval rules themselves and on any
        model that has an active approval rule."""
        if not self or self._abstract or self._transient \
                or self.env.context.get('skip_approval_history'):
            return ()
        if self._name not in ALWAYS_TRACKED_MODELS and (
                self._name.startswith(('approval.history', 'dynamic.approval', 'ir.', 'mail.',
                                       'bus.'))
                or self._name not in self.env['dynamic.approval.rule']._get_guard_map()):
            return ()
        return tuple(
            fname for fname in vals
            if fname in self._fields and self._fields[fname].store
            and fname not in MAGIC_COLUMNS and not fname.startswith(UNTRACKED_PREFIXES))
