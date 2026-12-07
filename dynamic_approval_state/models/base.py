from odoo import api, models

from .dynamic_approval_rule import SKIP_RECORD_MARKER, UI_RECORD_MARKER


class Base(models.AbstractModel):
    """Master data rules: new records wait archived for approval, changes of the watched
    fields wait aside. Only form saves of the web client are checked, unless the rule
    also checks calls from code."""
    _inherit = 'base'

    @api.model_create_multi
    def create(self, vals_list):
        if 'create' not in self._dyn_record_triggers():
            return super().create(vals_list)
        from_ui = self.env.context.get(UI_RECORD_MARKER) == self._name
        # records created inside this one (form lines) are covered by its approval
        records = super(Base, self.with_context(**{UI_RECORD_MARKER: False})).create(vals_list)
        self.env['dynamic.approval.rule']._hold_new_records(records, code_call=not from_ui)
        return records.with_env(self.env)

    def write(self, vals):
        triggers = self._dyn_record_triggers()
        if not self or not triggers:
            return super().write(vals)
        from_ui = self.env.context.get(UI_RECORD_MARKER) == self._name
        Rule = self.env['dynamic.approval.rule']
        held = {}
        if 'create' in triggers and vals.get('active'):
            held = dict.fromkeys(Rule._hold_unarchive(self, code_call=not from_ui), {'active'})
        if 'write' in triggers:
            others = self.browse([record_id for record_id in self.ids if record_id not in held])
            held.update(Rule._hold_changes(others, vals, code_call=not from_ui))
        if not held:
            return super().write(vals)
        free = self.browse([record_id for record_id in self.ids if record_id not in held])
        if free:
            super(Base, free).write(vals)
        for record in self.browse(list(held)):
            rest = {fname: value for fname, value in vals.items() if fname not in held[record.id]}
            if rest:
                super(Base, record).write(rest)
        return True

    def _dyn_record_triggers(self):
        if (self._abstract or self._transient or self.env.context.get(SKIP_RECORD_MARKER)
                or self._name.startswith(('dynamic.approval', 'approval.history', 'ir.',
                                          'mail.', 'bus.'))):
            return ()
        return self.env['dynamic.approval.rule']._get_record_rule_map().get(self._name, ())
