"""Candidate strategy derivation, shared by both browser channels.

The picker produces one element description (from ``PICK_SCRIPT`` on CDP or from
``content.js`` on the extension channel) and asks the driver for candidate
strategies. If each driver derived its own list, the two channels would drift
apart within a release or two — so derivation lives here and only **counting**
is channel-specific.

A candidate carries the proposal (``engine`` / ``value`` / ``note``); the driver
adds ``matched`` after counting it with its own engine (Playwright locator or a
``find`` command).
"""

from __future__ import annotations

import json
import re
from typing import Any

#: Implicit ARIA roles for plain HTML tags (used to propose ``role`` candidates).
IMPLICIT_ROLES: dict[str, str] = {
    "a": "link",
    "button": "button",
    "select": "combobox",
    "textarea": "textbox",
    "h1": "heading",
    "h2": "heading",
    "h3": "heading",
    "h4": "heading",
    "h5": "heading",
    "h6": "heading",
    "ul": "list",
    "ol": "list",
    "li": "listitem",
    "img": "img",
    "table": "table",
    "tr": "row",
    "td": "cell",
    "th": "columnheader",
}

INPUT_TYPE_ROLES: dict[str, str] = {
    "button": "button",
    "submit": "button",
    "reset": "button",
    "checkbox": "checkbox",
    "radio": "radio",
    "text": "textbox",
    "search": "textbox",
    "email": "textbox",
    "tel": "textbox",
    "url": "textbox",
}

#: Engine preference for candidate ordering (lower = tried earlier).
ENGINE_RANK: dict[str, int] = {
    "role": 0,
    "label": 1,
    "placeholder": 2,
    "test_id": 3,
    "text": 4,
    "css": 5,
    "xpath": 6,
}


def propose_candidates(info: dict[str, Any]) -> list[dict[str, Any]]:
    """Derive candidate strategies from a picked element description.

    Args:
        info: Element description as produced by the CDP pick script or by
            ``content.js``; keys are ``tag`` / ``id`` / ``classes`` / ``text`` /
            ``role`` / ``ariaLabel`` / ``nameAttr`` / ``placeholder`` /
            ``testId`` / ``inputType`` / ``labelText`` / ``nthOfType``.

    Returns:
        De-duplicated proposals ``{"engine", "value", "note"}`` in proposal
        order (most specific first). Counting and ranking happen in the driver.

    Example:
        >>> propose_candidates({"tag": "button", "id": "login-btn", "text": "登录"})[0]
        {'engine': 'role', 'value': {'role': 'button', 'name': '登录', 'exact': True}, 'note': 'role + 精确名'}
    """
    proposals: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add(engine: str, value: Any, note: str = "") -> None:
        fingerprint = json.dumps(
            {"engine": engine, "value": value}, ensure_ascii=False, sort_keys=True
        )
        if fingerprint in seen:
            return
        seen.add(fingerprint)
        proposals.append({"engine": engine, "value": value, "note": note})

    tag = str(info.get("tag") or "").lower()
    text = str(info.get("text") or "").strip()
    aria = str(info.get("ariaLabel") or "").strip()
    label_text = str(info.get("labelText") or "").strip()
    placeholder = str(info.get("placeholder") or "").strip()
    test_id = str(info.get("testId") or "").strip()
    element_id = str(info.get("id") or "").strip()
    input_type = str(info.get("inputType") or "").lower()
    classes = [
        item
        for item in str(info.get("classes") or "").split()
        if re.fullmatch(r"[A-Za-z_][\w-]*", item)
    ]
    accessible_name = (aria or text or placeholder or label_text)[:40]

    roles: list[str] = []
    explicit = str(info.get("role") or "").strip()
    if explicit:
        roles.append(explicit)
    if tag == "input":
        implicit = INPUT_TYPE_ROLES.get(input_type, "")
    else:
        implicit = IMPLICIT_ROLES.get(tag, "")
    if implicit and implicit not in roles:
        roles.append(implicit)

    for role_value in roles:
        if accessible_name:
            add(
                "role",
                {"role": role_value, "name": accessible_name, "exact": True},
                "role + 精确名",
            )
            add("role", {"role": role_value, "name": accessible_name}, "role + 子串名")
        else:
            add("role", {"role": role_value}, "仅 role")

    if label_text:
        add("label", label_text)
    if placeholder:
        add("placeholder", placeholder)
    if test_id:
        add("test_id", test_id)
    if text and len(text) <= 40:
        add("text", text)

    if element_id and re.fullmatch(r"[A-Za-z][\w-]*", element_id):
        add("css", f"#{element_id}", "id 选择器")
        add("xpath", f'//*[@id="{element_id}"]')

    nth = int(info.get("nthOfType") or 1)
    if classes:
        add("css", f"{tag}.{classes[0]}:nth-of-type({nth})", "类名 + 序号")
    add("css", f"{tag}:nth-of-type({nth})", "结构路径")

    if text and len(text) <= 40 and "'" not in text:
        add("xpath", f"//{tag}[normalize-space()='{text}']", "文本 xpath")

    return proposals


def rank_candidates(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sort candidates: unique match first, then engine rank, then match count.

    Args:
        candidates: Proposals already carrying ``matched``.

    Returns:
        A new list in display order.
    """
    return sorted(
        candidates,
        key=lambda item: (
            item["matched"] != 1,
            ENGINE_RANK.get(item["engine"], 99),
            item["matched"],
        ),
    )
