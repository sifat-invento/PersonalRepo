from odoo import api, fields, models


class ApprovalHistory(models.Model):
    _name = 'approval.history'
    _description = 'Approval History'
    _order = 'date desc, id desc'
    _rec_name = 'action_name'

    res_model = fields.Char(string='Document Model', required=True, index=True, readonly=True)
    res_id = fields.Many2oneReference(string='Document ID', model_field='res_model',
                                      required=True, index=True, readonly=True)
    res_name = fields.Char(string='Document', readonly=True)
    model_id = fields.Many2one('ir.model', string='Model', ondelete='cascade', readonly=True)
    field_id = fields.Many2one('ir.model.fields', string='Tracked Field', ondelete='set null',
                               readonly=True)
    field_label = fields.Char(string='Field', readonly=True)
    old_value = fields.Char(string='From', readonly=True)
    new_value = fields.Char(string='To', readonly=True)
    action_name = fields.Char(string='Action', readonly=True)
    user_id = fields.Many2one('res.users', string='Done By', required=True, readonly=True,
                              default=lambda self: self.env.user)
    date = fields.Datetime(required=True, readonly=True, default=fields.Datetime.now)
    amount = fields.Monetary(readonly=True)
    currency_id = fields.Many2one('res.currency', readonly=True)
    note = fields.Text(readonly=True)
    company_id = fields.Many2one('res.company', readonly=True,
                                 default=lambda self: self.env.company)
    dyn_request_id = fields.Many2one('dynamic.approval.request', string='Approval Request',
                                     ondelete='set null', readonly=True, index='btree_not_null')
    dyn_request_line_id = fields.Many2one('dynamic.approval.request.line',
                                          string='Approval Level', ondelete='set null',
                                          readonly=True)

    @api.model
    def _log_changes(self, records, field_names, old_values):
        """Create one history line per field of ``records`` that changed.

        :param old_values: {record id: {field name: value before the write}}
        """
        # only an amount field of the record itself (no relation path) is logged
        amount_field = self.env['dynamic.approval.rule'].sudo().search([
            ('model_name', '=', records._name), ('amount_field_path', '!=', False),
            ('amount_field_path', 'not like', '.'),
        ], limit=1).amount_field_path
        vals_list = [
            self._prepare_history_vals(record, fname, old_values[record.id][fname], record[fname],
                                       amount_field)
            for record in records.sudo()
            for fname in field_names
            if old_values[record.id][fname] != record[fname]
        ]
        return self.sudo().create(vals_list) if vals_list else self

    def _prepare_history_vals(self, record, fname, old, new, amount_field=False):
        field = record._fields[fname]
        ir_field = self.env['ir.model.fields']._get(record._name, fname)
        amount = currency = False
        if amount_field and amount_field in record._fields:
            amount = record[amount_field]
            currency_field = record._fields[amount_field].type == 'monetary' \
                and record._fields[amount_field].get_currency_field(record)
            currency = currency_field and record[currency_field]
        return {
            'res_model': record._name,
            'res_id': record.id,
            'res_name': record.display_name,
            'model_id': self.env['ir.model']._get_id(record._name),
            'field_id': ir_field.id,
            'field_label': ir_field.field_description,
            'old_value': self._format_value(record, field, old),
            'new_value': self._format_value(record, field, new),
            'action_name': self.env._('Changed'),
            'user_id': self.env.user.id,
            'amount': amount or 0.0,
            'currency_id': (currency or self.env.company.currency_id).id,
            'company_id': (record.company_id.id if 'company_id' in record._fields
                           and record._fields['company_id'].type == 'many2one'
                           and record.company_id else self.env.company.id),
        }

    @api.model
    def _format_value(self, record, field, value):
        if field.type == 'selection':
            return dict(field._description_selection(record.env)).get(value, value) or ''
        if field.type == 'boolean':
            return self.env._('Yes') if value else self.env._('No')
        if field.type in ('many2one', 'many2many', 'one2many'):
            return ', '.join(value.mapped('display_name'))
        if field.type in ('integer', 'float', 'monetary'):
            return str(value or 0)
        if field.type == 'binary':
            return self.env._('File') if value else ''
        return str(value) if value not in (False, None) else ''

    @api.model
    def action_open_for_records(self, res_model, res_ids):
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._('Approval History'),
            'res_model': 'approval.history',
            'view_mode': 'list,form',
            'domain': [('res_model', '=', res_model), ('res_id', 'in', res_ids)],
            'context': {'create': False},
        }

    def action_open_document(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': self.res_model,
            'res_id': self.res_id,
            'view_mode': 'form',
        }
