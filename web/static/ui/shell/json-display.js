"use strict";
// Shared by both Explorer pages. Keep the original text, including whitespace.
(() => {
    const tokens = /"(?:\\.|[^"\\])*"|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|\b(?:true|false|null)\b/g;
    const rendered = new WeakMap();
    function highlight(pre, source, knownJson = false) {
        if (rendered.get(pre) === source && pre.querySelector(".json-token"))
            return;
        if (!knownJson) {
            if (!/^\s*[[{]/.test(source))
                return;
            try {
                JSON.parse(source);
            }
            catch {
                return;
            }
        }
        const fragment = document.createDocumentFragment();
        let end = 0;
        for (const match of source.matchAll(tokens)) {
            fragment.append(source.slice(end, match.index));
            const token = document.createElement("span");
            const word = match[0];
            end = match.index + word.length;
            const kind = word.startsWith('"') ? (/^\s*:/.test(source.slice(end, end + 128)) ? "key" : "string")
                : /[-\d]/.test(word.charAt(0)) ? "number" : "literal";
            token.className = "json-token json-" + kind;
            token.textContent = word;
            fragment.append(token);
        }
        if (!end)
            return;
        fragment.append(source.slice(end));
        rendered.set(pre, source);
        pre.replaceChildren(fragment);
    }
    const editors = new WeakMap();
    function preview(control) {
        let panel = editors.get(control);
        if (!panel) {
            panel = document.createElement("details");
            panel.className = "json-preview";
            const label = document.createElement("summary");
            label.textContent = "JSON preview";
            panel.append(label, document.createElement("pre"));
            (control.closest("label") || control).after(panel);
            editors.set(control, panel);
            control.addEventListener("input", () => preview(control));
            panel.addEventListener("toggle", () => { if (panel?.open)
                preview(control); });
        }
        const pre = panel.querySelector("pre");
        try {
            JSON.parse(control.value);
            if (pre.textContent !== control.value)
                pre.textContent = control.value;
            highlight(pre, control.value, true);
        }
        catch (error) {
            pre.textContent = control.value.trim() ? error instanceof Error ? error.message : "Invalid JSON" : "Enter JSON to preview it.";
        }
    }
    function scan(element) {
        if (!(element instanceof Element) || element.closest(".json-token"))
            return;
        const selector = "pre, textarea[data-json-editor], #proposalSeedTemplate";
        for (const item of element.matches(selector) ? [element] : element.querySelectorAll(selector)) {
            if (item instanceof HTMLTextAreaElement)
                preview(item);
            else if (item instanceof HTMLPreElement)
                highlight(item, item.textContent ?? "", item.getAttribute("aria-label") === "JSON preview");
        }
    }
    scan(document.body);
    new MutationObserver(records => {
        for (const record of records) {
            if (record.target instanceof HTMLPreElement)
                scan(record.target);
            else
                for (const added of record.addedNodes)
                    scan(added);
        }
    }).observe(document.body, { childList: true, subtree: true });
})();
