from dateutil import parser as dparser

from odoo import api, models


class StockMove(models.Model):
    _inherit = 'stock.move'

    @api.model
    def split_lots(self, lots):
        """Import Lots accepts `lot;qty;mfg date;expiry date`: with two dates on a line,
        the first is the Manufacturing Date and the second the Expiry Date."""
        vals_list = super().split_lots(lots)
        lines = [line for line in (lots or '').split('\n') if line]
        if len(lines) != len(vals_list):
            return vals_list
        for vals, line in zip(vals_list, lines):
            parts = line.replace(';', '\t').split('\t')[1:]
            options = self._get_formating_options(parts)
            dates = []
            for part in parts:
                try:
                    float(part)
                    continue  # quantity
                except ValueError:
                    pass
                try:
                    dates.append(dparser.parse(part, **options))
                except (ValueError, OverflowError):
                    continue
            if len(dates) >= 2:
                vals['isl_mfg_date'] = dates[0].date()
                vals['expiration_date'] = dates[1]
            elif len(dates) == 1 and self.product_id.isl_use_mfg_date and not self.product_id.use_expiration_date:
                vals['isl_mfg_date'] = dates[0].date()
        return vals_list
