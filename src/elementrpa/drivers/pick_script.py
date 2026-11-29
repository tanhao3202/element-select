"""JavaScript injected into the page for element picking.

The script draws a hover outline, captures the next click (or Esc), and resolves
with a JSON-serialisable description of the clicked element.
"""

PICK_SCRIPT = r"""
(timeoutMs) => new Promise((resolve) => {
  const overlay = document.createElement('div');
  overlay.style.cssText = [
    'position:fixed', 'left:0', 'top:0', 'width:0', 'height:0',
    'pointer-events:none', 'z-index:2147483647',
    'border:2px solid #ff3b30', 'background:rgba(255,59,48,0.12)',
    'border-radius:2px'
  ].join(';');
  document.documentElement.appendChild(overlay);

  let done = false;

  function describe(el) {
    const text = (el.innerText || el.textContent || '')
      .replace(/\s+/g, ' ').trim().slice(0, 80);
    let nth = 1;
    let sib = el;
    while ((sib = sib.previousElementSibling)) {
      if (sib.tagName === el.tagName) nth += 1;
    }
    const rect = el.getBoundingClientRect();
    return {
      tag: el.tagName.toLowerCase(),
      id: el.id || '',
      classes: typeof el.className === 'string' ? el.className : '',
      text: text,
      role: el.getAttribute('role') || '',
      ariaLabel: el.getAttribute('aria-label') || '',
      nameAttr: el.getAttribute('name') || '',
      placeholder: el.getAttribute('placeholder') || '',
      testId: el.getAttribute('data-testid') || el.getAttribute('data-test-id') || '',
      inputType: el.getAttribute('type') || '',
      labelText: (el.labels && el.labels.length) ? el.labels[0].innerText.trim() : '',
      nthOfType: nth,
      rect: { x: rect.x, y: rect.y, width: rect.width, height: rect.height },
      outer: el.outerHTML.slice(0, 300)
    };
  }

  function finish(value) {
    if (done) return;
    done = true;
    document.removeEventListener('mousemove', onMove, true);
    document.removeEventListener('click', onClick, true);
    document.removeEventListener('keydown', onKey, true);
    overlay.remove();
    resolve(value);
  }

  function onMove(e) {
    const el = document.elementFromPoint(e.clientX, e.clientY);
    if (!el) return;
    const r = el.getBoundingClientRect();
    overlay.style.left = r.left + 'px';
    overlay.style.top = r.top + 'px';
    overlay.style.width = r.width + 'px';
    overlay.style.height = r.height + 'px';
  }

  function onClick(e) {
    e.preventDefault();
    e.stopPropagation();
    const el = document.elementFromPoint(e.clientX, e.clientY);
    finish(el ? describe(el) : null);
  }

  function onKey(e) {
    if (e.key === 'Escape') {
      e.preventDefault();
      finish(null);
    }
  }

  document.addEventListener('mousemove', onMove, true);
  document.addEventListener('click', onClick, true);
  document.addEventListener('keydown', onKey, true);
  setTimeout(() => finish(null), timeoutMs);
})
"""
