import { Component } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

/**
 * Approval levels shown as a status bar, placed just before the document's own
 * status bar: Request ✓ › Manager › CEO | RFQ › RFQ Sent › Purchase Order
 */
export class DynApprovalSteps extends Component {
    static template = "dynamic_approval_state.DynApprovalSteps";
    static props = { ...standardFieldProps };

    get steps() {
        let steps;
        try {
            steps = JSON.parse(this.props.record.data[this.props.name] || "[]");
        } catch {
            return [];
        }
        // the status bar is laid out right-to-left (row-reverse), like Odoo's own
        return Array.isArray(steps) ? steps.reverse() : [];
    }
}

export const dynApprovalSteps = {
    component: DynApprovalSteps,
    displayName: "Approval Steps",
    supportedTypes: ["text", "char"],
};

registry.category("fields").add("dyn_approval_steps", dynApprovalSteps);
