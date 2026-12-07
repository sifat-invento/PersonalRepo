from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Domain

CLASSIFICATION_TYPES = [
    ('product_line', "Model / Product Line"),
    ('class', "Class"),
    ('item_type', "Item Type"),
    ('gender', "Gender"),
    ('theme', "Theme"),
    ('size', "Size"),
    ('color', "Color"),
    ('status', "Status"),
]

# classification type -> product.template field holding it
CLASSIFICATION_FIELDS = {
    'product_line': 'isl_product_line_id',
    'class': 'isl_class_id',
    'item_type': 'isl_item_type_id',
    'gender': 'isl_gender_id',
    'theme': 'isl_theme_id',
    'size': 'isl_size_id',
    'color': 'isl_color_id',
    'status': 'isl_status_id',
}


class IslProductClassification(models.Model):
    """One master for the small product-master value lists of the BRD
    (Model / Product Line, Class, Item Type, Gender, Theme, Size, Color, Status)."""
    _name = 'isl.product.classification'
    _description = "Product Classification Value"
    _order = 'classification_type, sequence, name'

    name = fields.Char(required=True, translate=True)
    classification_type = fields.Selection(CLASSIFICATION_TYPES, string="Type", required=True, index=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    isl_is_tester = fields.Boolean(
        string="Tester", help="Item Type of tester products: their sales orders need no Customer PO Reference.")

    _name_type_uniq = models.Constraint(
        'UNIQUE(name, classification_type)', "This value already exists for this type.")

    @api.model
    def _search_display_name(self, operator, value):
        # Excel import sets the type of the column (see ir.fields.converter)
        domain = super()._search_display_name(operator, value)
        if classification_type := self.env.context.get('isl_classification_type'):
            domain = Domain(domain) & Domain('classification_type', '=', classification_type)
        return domain

    @api.model
    def name_create(self, name):
        if classification_type := self.env.context.get('isl_classification_type'):
            value = self.create({'name': name, 'classification_type': classification_type})
            return value.id, value.display_name
        return super().name_create(name)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_referenced(self):
        Template = self.env['product.template'].with_context(active_test=False)
        for value in self:
            field_name = CLASSIFICATION_FIELDS[value.classification_type]
            if Template.search_count([(field_name, '=', value.id)], limit=1):
                raise UserError(self.env._("%s is used on products. Archive it instead.", value.display_name))
