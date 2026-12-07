from odoo import models


class AccountMove(models.Model):
    _inherit = 'account.move'

    def _post(self, soft=True):
        posted = super()._post(soft=soft)
        # Same transaction as the post: the invoice and its outbox row commit together or not at all
        self.env['isl.invoice.sync.queue']._sync_enqueue(self.filtered(lambda m: m.state == 'posted'))
        return posted
