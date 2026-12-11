"""Turns the current page into a compact, numbered list of interactive elements for the LLM."""
import json

_SNAPSHOT_JS = r"""
(opts) => {
  const MAX = opts.maxElements, clean = t => (t || '').replace(/\s+/g, ' ').trim();
  document.querySelectorAll('[data-aj-idx]').forEach(e => e.removeAttribute('data-aj-idx'));
  const vis = el => {
    const r = el.getBoundingClientRect(), s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' && s.opacity !== '0';
  };
  const dialogs = [...document.querySelectorAll('[role=dialog], [aria-modal=true], dialog[open]')].filter(vis)
    .filter(d => d.querySelector('input, select, textarea, button'));
  const root = dialogs.length ? dialogs[dialogs.length - 1] : document.body;

  const byIds = ids => (ids || '').split(/\s+/).map(id => document.getElementById(id)).filter(Boolean).map(n => n.innerText).join(' ');
  const labelOf = el => {
    let t = el.getAttribute('aria-label') || byIds(el.getAttribute('aria-labelledby'));
    if (!t && el.id) { const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`); if (l) t = l.innerText; }
    if (!t) { const l = el.closest('label'); if (l) t = l.innerText; }
    if (!t) {
      let p = el.parentElement;
      for (let i = 0; i < 4 && p && !t; i++) {
        const x = clean(p.innerText);
        if (x && x.length < 250) t = x;
        p = p.parentElement;
      }
    }
    return clean(t).slice(0, 160);
  };
  const groupOf = el => {
    const fs = el.closest('fieldset');
    if (fs) { const lg = fs.querySelector('legend'); if (lg) return clean(lg.innerText).slice(0, 200); }
    const g = el.closest('[role=radiogroup], [role=group]');
    if (g) return clean(g.getAttribute('aria-label') || byIds(g.getAttribute('aria-labelledby'))).slice(0, 200);
    return '';
  };

  const sel = 'input:not([type=hidden]), textarea, select, button, a[href], [role=button], [role=link], [role=checkbox], ' +
              '[role=radio], [role=combobox], [role=option], [role=menuitem], [role=tab], [role=switch], [role=textbox], ' +
              '[role=listbox], [contenteditable=true]';
  const cands = [];
  root.querySelectorAll(sel).forEach((el, order) => {
    const tag = el.tagName.toLowerCase(), type = (el.getAttribute('type') || '').toLowerCase();
    const isFile = tag === 'input' && type === 'file', isCheck = tag === 'input' && (type === 'checkbox' || type === 'radio');
    if (el.disabled || el.getAttribute('aria-disabled') === 'true') return;
    if (!vis(el)) {
      if (!(isFile || isCheck)) return;
      const host = el.closest('label') || el.parentElement;
      if (!host || !vis(host)) return;
    }
    const field = ['input', 'textarea', 'select'].includes(tag) || ['combobox', 'checkbox', 'radio', 'textbox', 'switch', 'listbox', 'option'].includes(el.getAttribute('role'));
    const prio = field ? 0 : (tag === 'a' ? 2 : 1);
    if (tag === 'a' && !clean(el.innerText) && !el.getAttribute('aria-label')) return;
    cands.push({el, order, prio, tag, type, isCheck, isFile});
  });
  const chosen = cands.slice().sort((a, b) => a.prio - b.prio || a.order - b.order).slice(0, MAX).sort((a, b) => a.order - b.order);

  const out = chosen.map((c, i) => {
    const el = c.el, item = {i, tag: c.tag};
    if (c.type) item.type = c.type;
    const role = el.getAttribute('role'); if (role) item.role = role;
    const text = clean(el.innerText).slice(0, 100);
    const isField = ['input', 'textarea', 'select'].includes(c.tag) || ['combobox', 'textbox'].includes(role);
    const label = isField || c.isCheck ? labelOf(el) : clean(el.getAttribute('aria-label') || '').slice(0, 120);
    if (label) item.label = label;
    if (text && text !== label && !isField) item.text = text;
    if (text && text !== label && role === 'combobox' && c.tag !== 'input') item.value = text;
    if (c.isCheck) { const g = groupOf(el); if (g) item.group = g; item.checked = el.checked; }
    if (el.hasAttribute('aria-checked')) item.checked = el.getAttribute('aria-checked') === 'true';
    if (el.hasAttribute('aria-selected')) item.selected = el.getAttribute('aria-selected') === 'true';
    if (el.placeholder) item.placeholder = clean(el.placeholder).slice(0, 80);
    if (el.required || el.getAttribute('aria-required') === 'true') item.required = true;
    if (c.isFile) item.accept = el.getAttribute('accept') || '';
    if ((c.tag === 'input' || c.tag === 'textarea') && !c.isCheck && !c.isFile && el.value) item.value = el.value.slice(0, 120);
    if (c.tag === 'select') {
      item.value = el.options[el.selectedIndex] ? clean(el.options[el.selectedIndex].text) : '';
      item.options = [...el.options].slice(0, 60).map(o => clean(o.text)).filter(Boolean);
    }
    if (el.hasAttribute('aria-expanded')) item.expanded = el.getAttribute('aria-expanded') === 'true';
    if (el.getAttribute('aria-invalid') === 'true') item.invalid = true;
    if (c.tag === 'input' || c.tag === 'textarea') {
      const ids = (el.id + ' ' + (el.name || '')).toLowerCase(), mode = (el.getAttribute('inputmode') || '').toLowerCase();
      if (c.type === 'number' || mode === 'numeric' || mode === 'decimal' || ids.includes('numeric')) item.numeric = true;
      ['min', 'max', 'minlength', 'maxlength', 'pattern'].forEach(a => { const v = el.getAttribute(a); if (v && v !== '-1') item[a] = v.slice(0, 60); });
    }
    const said = clean(byIds(el.getAttribute('aria-describedby')) + ' ' + byIds(el.getAttribute('aria-errormessage')));
    if (said && said !== label) item.hint = said.slice(0, 160);
    el.setAttribute('data-aj-idx', String(i));
    return item;
  });

  const errors = [...new Set([...root.querySelectorAll('[role=alert], [aria-live=assertive], .error, [class*="error-message"], [class*="errorMessage"], [class*="invalid-feedback"]')]
    .filter(vis).map(e => clean(e.innerText)).filter(t => t && t.length < 250))].slice(0, 10);
  return {url: location.href, title: document.title, in_dialog: root !== document.body, elements: out, errors,
          text: clean(root.innerText).slice(0, opts.maxText)};
}
"""


def take(page, max_elements: int = 150, max_text: int = 3000) -> dict:
    return page.evaluate(_SNAPSHOT_JS, {"maxElements": max_elements, "maxText": max_text})


def describe(snap: dict) -> str:
    """Formats a snapshot as short lines, one element per line."""
    lines = []
    for el in snap["elements"]:
        attrs = {k: v for k, v in el.items() if k not in ("i", "tag")}
        lines.append(f"[{el['i']}] {el['tag']} " + json.dumps(attrs, ensure_ascii=False))
    errs = "\n".join(f"- {e}" for e in snap["errors"]) or "none"
    where = "inside a dialog/modal" if snap["in_dialog"] else "full page"
    return (f"URL: {snap['url']}\nTitle: {snap['title']}\nScope: {where}\n"
            f"Visible error messages:\n{errs}\n\nInteractive elements:\n" + "\n".join(lines) +
            f"\n\nVisible text (trimmed):\n{snap['text']}")


CAPTCHA_PHRASES = ("verify you are human", "i'm not a robot", "i am not a robot", "are you a robot",
                   "complete the security check", "press and hold", "security verification",
                   "confirm you are human", "prove you're human")
