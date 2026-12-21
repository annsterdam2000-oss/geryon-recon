// panel/modules/utils.js

export function field(name, value, cls = "") {
    const v = (value === null || value === undefined || value === "")
        ? "—" : value;
    return `<tr class="${cls}"><td class="k">${escapeHtml(name)}</td><td class="v">${escapeHtml(String(v))}</td></tr>`;
}

export function fmtDate(s) {
    if (!s) return null;
    try { return new Date(s).toLocaleString("ru-RU"); }
    catch { return s; }
}

export function escapeHtml(s) {
    return String(s)
        .replaceAll("&", "&amp;")
        .replaceAll("<", "&lt;")
        .replaceAll(">", "&gt;")
        .replaceAll('"', "&quot;");
}

export function simpleHash(str) {
    let h = 0;
    for (let i = 0; i < str.length; i++) {
        h = ((h << 5) - h + str.charCodeAt(i)) | 0;
    }
    return h;
}

export function safeHttpUrl(value) {
    try {
        const url = new URL(String(value));
        if (!["http:", "https:"].includes(url.protocol)) return null;
        if (url.username || url.password) return null;
        return url.href;
    } catch {
        return null;
    }
}

export function safeHttpsUrl(value) {
    const url = safeHttpUrl(value);
    return url && url.startsWith("https://") ? url : null;
}

export function fieldHtml(name, safeMarkup, cls = "") {
    return `<tr class="${escapeHtml(cls)}"><td class="k">${escapeHtml(name)}</td><td class="v">${safeMarkup}</td></tr>`;
}
