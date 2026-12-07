import { Component } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { CharField } from "@web/views/fields/char/char_field";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

/**
 * Button Label / Button Method of an approval rule as dropdowns of the buttons on the
 * selected model's form (field ``button_choices``). Mode "label" lists the labels;
 * mode "method" lists the methods of the chosen label (all methods when the label is
 * not on the form). The current value is always kept as an option. Without buttons,
 * or for New Record / Field Change rules, the field is a plain text input.
 */
export class DynButtonSelect extends Component {
    static template = "dynamic_approval_state.DynButtonSelect";
    static components = { CharField };
    static props = {
        ...standardFieldProps,
        mode: { type: String },
        placeholder: { type: String, optional: true },
    };

    get value() {
        return this.props.record.data[this.props.name] || "";
    }

    get choices() {
        const choices = this.props.record.data.button_choices;
        return Array.isArray(choices) ? choices : [];
    }

    get useSelect() {
        return this.props.record.data.trigger === "button" && this.choices.length > 0;
    }

    get options() {
        let values;
        if (this.props.mode === "label") {
            values = this.choices.map((choice) => choice.label);
        } else {
            const label = this.props.record.data.button_label;
            const ofLabel = this.choices.filter((choice) => choice.label === label);
            values = (ofLabel.length ? ofLabel : this.choices).map((choice) => choice.method);
        }
        values = [...new Set(values)];
        if (this.value && !values.includes(this.value)) {
            values.unshift(this.value);
        }
        return values;
    }

    get charProps() {
        const { mode, ...props } = this.props;
        return props;
    }

    onChange(ev) {
        this.props.record.update({ [this.props.name]: ev.target.value || false });
    }
}

export const dynButtonSelect = {
    component: DynButtonSelect,
    displayName: "Button Picker",
    supportedTypes: ["char"],
    extractProps: ({ options, placeholder }) => ({
        mode: options.mode === "label" ? "label" : "method",
        placeholder,
    }),
};

registry.category("fields").add("dyn_button_select", dynButtonSelect);
