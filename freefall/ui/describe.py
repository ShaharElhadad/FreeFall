"""Human-readable step labels for the working card, in the interface language."""

from __future__ import annotations

from ..actions import Action
from .strings import quoted, tr


def _get(key: str) -> str | None:
    s = tr(key)
    return None if s == key else s


def describe(a: Action) -> str:
    text = a.text or ""
    short = text if len(text) <= 32 else text[:31] + "…"
    if a.kind == "element":
        if short and a.element_action in ("click", "invoke", "double_click", "right_click"):
            return tr("desc.el.clicking").format(quoted=quoted(short))  # "Clicking “Send”"
        tpl = _get(f"desc.el.{a.element_action}") or tr("desc.el.other")
        return tpl.format(quoted=quoted(short))
    tpl = _get(f"desc.{a.kind}")
    if tpl is None:
        return a.describe()
    return tpl.format(combo=a.combo or "", quoted=quoted(short), n=len(text))
