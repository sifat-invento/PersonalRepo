from odoo import api, models

from .isl_product_classification import CLASSIFICATION_FIELDS

FIELD_TYPES = {field_name: classification_type for classification_type, field_name in CLASSIFICATION_FIELDS.items()}


class IrFieldsConverter(models.AbstractModel):
    _inherit = 'ir.fields.converter'

    @api.model
    def db_id_for(self, model, field, subfield, value, savepoint):
        # import matches names without the field domain: "100 ML" exists as Size and as Product Line
        if field.comodel_name == 'isl.product.classification' and field.name in FIELD_TYPES:
            self = self.with_context(isl_classification_type=FIELD_TYPES[field.name])
        return super().db_id_for(model, field, subfield, value, savepoint)
