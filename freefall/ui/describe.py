"""Human-readable step labels for the working card, in the interface language."""

from __future__ import annotations

from ..actions import Action
from .strings import language

_HE = {
    "click": "לחיצה", "double_click": "לחיצה כפולה", "triple_click": "בחירת שורה", "move": "הצבעה",
    "mouse_down": "לחיצה ממושכת", "mouse_up": "שחרור", "drag": "גרירה", "scroll": "גלילה",
    "key": "מקש {combo}", "hold_key": "החזקת {combo}", "type": "הקלדה: ״{text}״", "wait": "המתנה",
    "screenshot": "מסתכל על המסך", "zoom": "מתקרב לפרט", "cursor_position": "בודק את מיקום העכבר",
    "path": "ציור", "paste": "הדבקת {n} תווים", "ui_list": "קורא את רכיבי החלון",
}
_HE_ELEMENT = {
    "click": "לחיצה על רכיב", "double_click": "לחיצה כפולה על רכיב", "right_click": "לחיצה ימנית על רכיב",
    "invoke": "הפעלת רכיב", "focus": "מעבר לרכיב", "set_value": "מילוי שדה: ״{text}״", "toggle": "סימון",
    "select": "בחירה", "expand": "פתיחת רשימה", "collapse": "סגירת רשימה",
}


def describe(a: Action) -> str:
    if language() != "he":
        return a.describe()
    text = (a.text or "")
    short = text if len(text) <= 32 else text[:31] + "…"
    if a.kind == "element":
        tpl = _HE_ELEMENT.get(a.element_action, "פעולה על רכיב")
        return tpl.format(text=short)
    tpl = _HE.get(a.kind)
    if tpl is None:
        return a.describe()
    return tpl.format(combo=a.combo or "", text=short, n=len(text))
