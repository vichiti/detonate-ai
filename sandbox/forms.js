// Runs inside the page. Finds fields that ask for secrets and where they are sent.
// Returns: [{action, method, cross_origin, fields: [{name, kind}]}]
() => {
  const SKIP_TYPES = new Set(["hidden", "submit", "button", "reset", "image", "checkbox", "radio", "file"]);

  function labelText(el) {
    let text = "";
    if (el.id) {
      const label = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (label) text += " " + label.innerText;
    }
    const wrapping = el.closest("label");
    if (wrapping) text += " " + wrapping.innerText;
    return text;
  }

  function kindOf(el) {
    const type = (el.getAttribute("type") || "").toLowerCase();
    const autocomplete = (el.getAttribute("autocomplete") || "").toLowerCase();
    const text = [el.name, el.id, el.placeholder, el.getAttribute("aria-label"), labelText(el)]
      .join(" ")
      .toLowerCase();

    // UPI PIN first: it is often a type=password field.
    if (/upi\s*pin|\bm-?pin\b/.test(text)) return "upi_pin";
    if (type === "password") return "password";
    if (autocomplete === "one-time-code" || /\botp\b|one[\s-]?time|verification code/.test(text)) return "otp";
    if (autocomplete.startsWith("cc-") || /card|cvv|cvc|expiry|\bexp\b/.test(text)) return "card";
    if (/password|passcode/.test(text)) return "password";
    return null;
  }

  const groups = new Map(); // form element (or null for loose fields) -> fields
  for (const el of document.querySelectorAll("input, textarea")) {
    if (SKIP_TYPES.has((el.getAttribute("type") || "").toLowerCase())) continue;
    const kind = kindOf(el);
    if (!kind) continue;
    const key = el.form || null;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push({ name: el.name || el.id || null, kind });
  }

  const results = [];
  for (const [form, fields] of groups) {
    if (form) {
      const action = form.action; // the browser resolves it to a full URL
      results.push({
        action,
        method: (form.method || "get").toLowerCase(),
        cross_origin: new URL(action).origin !== location.origin,
        fields,
      });
    } else {
      // Sensitive fields outside a <form>: sent by JavaScript, target unknown.
      results.push({ action: null, method: null, cross_origin: null, fields });
    }
  }
  return results;
}
