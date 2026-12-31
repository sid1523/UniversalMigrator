function escapeHtml(text) {
    return String(text)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;");
}

function lookupPath(ctx, path) {
    const parts = path.trim().split(".");
    let cur = ctx;
    for (const p of parts) {
        if (cur === null || cur === undefined) return undefined;
        cur = cur[p];
    }
    return cur;
}

function renderTemplate(tpl, ctx) {
    let out = tpl.replace(/\{\{#each\s+([^}]+)\}\}([\s\S]*?)\{\{\/each\}\}/g, (_, key, body) => {
        const arr = lookupPath(ctx, key);
        if (!Array.isArray(arr)) return "";
        return arr.map((item) => renderTemplate(body, { ...ctx, item })).join("");
    });
    out = out.replace(/\{\{#if\s+([^}]+)\}\}([\s\S]*?)\{\{\/if\}\}/g, (_, key, body) => {
        return lookupPath(ctx, key) ? renderTemplate(body, ctx) : "";
    });
    out = out.replace(/\{\{\s*([^}]+)\s*\}\}/g, (_, key) => {
        const val = lookupPath(ctx, key);
        return val === undefined ? "" : escapeHtml(val);
    });
    return out;
}

const template =
    "User={{user.name}}|{{#if user.admin}}ADMIN|{{/if}}Items=[{{#each items}}{{item.name}}:{{item.qty}};{{/each}}]";
const context = {
    user: { name: "Ada & <Co>", admin: true },
    items: [
        { name: "pen", qty: 2 },
        { name: "pad", qty: 5 },
    ],
};
console.log(renderTemplate(template, context));
