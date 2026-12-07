import { browser } from "@web/core/browser/browser";
import { registry } from "@web/core/registry";
import { useBus } from "@web/core/utils/hooks";
import { menuService } from "@web/webclient/menus/menu_service";
import { Component, reactive, useState } from "@odoo/owl";

/**
 * BRD Reports loading feedback.
 *
 * Opening a report from a BRD Reports menu can take a few seconds (the report
 * is computed before it is shown). Odoo's own indicator is a small "Loading"
 * label in a corner, so users could not tell anything was happening. While a
 * menu of the BRD Reports app is loading, show a progress bar under the navbar and a
 * dimmed content area with the report name. The navbar stays clickable, so the
 * user can switch to another report.
 */

const BRD_APP_XMLID = "isl_bib_brd_report_base.isl_menu_brd_reports_root";
const SHOW_OVERLAY_DELAY = 150; // ms, avoids a flash when the report opens fast

export const brdLoadingState = reactive({ token: 0, active: false, overlay: false, label: "" });

let overlayTimer = null;

function stop(token) {
    if (token !== undefined && token !== brdLoadingState.token) {
        return; // a newer menu click owns the indicator
    }
    browser.clearTimeout(overlayTimer);
    brdLoadingState.active = false;
    brdLoadingState.overlay = false;
}

function start(label) {
    const token = ++brdLoadingState.token;
    browser.clearTimeout(overlayTimer);
    brdLoadingState.label = label;
    brdLoadingState.active = true;
    brdLoadingState.overlay = false;
    overlayTimer = browser.setTimeout(() => {
        if (brdLoadingState.token === token && brdLoadingState.active) {
            brdLoadingState.overlay = true;
        }
    }, SHOW_OVERLAY_DELAY);
    return token;
}

function isBrdMenu(menus, menu) {
    // any menu of the BRD Reports app, whichever department module added it
    const app = menu.appID && menus.getMenu(menu.appID);
    return app?.xmlid === BRD_APP_XMLID;
}

const originalStart = menuService.start;
// menuService.start is async in Odoo 19: patch the service it resolves to.
menuService.start = async function (env, ...args) {
    const menus = await originalStart.call(this, env, ...args);
    const originalSelectMenu = menus.selectMenu.bind(menus);
    menus.selectMenu = async (menu) => {
        const menuRecord = typeof menu === "number" ? menus.getMenu(menu) : menu;
        if (!menuRecord?.actionID || !isBrdMenu(menus, menuRecord)) {
            return originalSelectMenu(menu);
        }
        const token = start(menuRecord.name);
        try {
            return await originalSelectMenu(menu);
        } finally {
            stop(token);
        }
    };
    return menus;
};

export class BrdLoadingIndicator extends Component {
    static template = "isl_bib_brd_report_base.BrdLoadingIndicator";
    static props = {};

    setup() {
        this.state = useState(brdLoadingState);
        // The report is on screen (or another action replaced it).
        useBus(this.env.bus, "ACTION_MANAGER:UI-UPDATED", () => stop());
    }
}

registry.category("main_components").add("IslBrdV2LoadingIndicator", {
    Component: BrdLoadingIndicator,
});
