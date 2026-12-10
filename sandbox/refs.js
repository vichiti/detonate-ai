// Lists what a person could see and use on the page, one line per element: role "name" [ref_N].
// Refs are stored on the elements (data-detonate-ref) and never renumbered, so they stay valid
// until the page changes. Page text is untrusted: it is only quoted, never followed.
// Argument: "interactive" (only things to click or fill) or "all".
(filter) => {
  window.__detonateNextRef = window.__detonateNextRef || 1;
  const visible = (el) => {
    const box = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    return box.width > 0 && box.height > 0 && style.visibility !== "hidden" && style.display !== "none";
  };
  const roleOf = (el) => {
    const tag = el.tagName.toLowerCase();
    if (el.getAttribute("role")) return el.getAttribute("role");
    if (tag === "a") return "link";
    if (tag === "button" || (tag === "input" && ["submit", "button"].includes(el.type))) return "button";
    if (tag === "input" && el.type === "checkbox") return "checkbox";
    if (tag === "input" || tag === "textarea") return "textbox";
    if (tag === "select") return "combobox";
    if (/^h[1-6]$/.test(tag)) return "heading";
    return "text";
  };
  const nameOf = (el) => {
    let name = el.getAttribute("aria-label") || "";
    if (!name && el.id) {
      const label = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (label) name = label.innerText;
    }
    if (!name) name = el.placeholder || el.value && el.type === "submit" && el.value || el.innerText || el.name || "";
    return name.replace(/\s+/g, " ").trim().slice(0, 120);
  };
  const interactive = "a[href], button, input:not([type=hidden]), select, textarea, [role=button], [onclick]";
  const selector = filter === "interactive" ? interactive : interactive + ", h1, h2, h3, p, li, label, .alert";
  const lines = [];
  for (const el of document.querySelectorAll(selector)) {
    if (!visible(el)) continue;
    if (!el.dataset.detonateRef) el.dataset.detonateRef = "ref_" + window.__detonateNextRef++;
    const role = roleOf(el);
    const extra = role === "textbox" && el.value ? ` value="${el.value.slice(0, 40)}"` : "";
    lines.push(`${role} "${nameOf(el)}"${extra} [${el.dataset.detonateRef}]`);
  }
  return lines.join("\n");
}
