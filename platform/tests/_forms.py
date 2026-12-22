"""Lecture d'un formulaire HTML comme le ferait un navigateur : ce qui serait envoyé sans rien modifier."""
from __future__ import annotations

from html.parser import HTMLParser


class _Form(HTMLParser):
    def __init__(self, action: str) -> None:
        super().__init__(convert_charrefs=True)
        self.action, self.inside, self.found = action, False, False
        self.data: dict[str, list[str]] = {}
        self.select: list | None = None      # [nom, valeur choisie, première valeur]
        self.area: list | None = None        # [nom, texte]

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form":
            self.inside = a.get("action") == self.action and not self.found
            self.found = self.found or self.inside
        if not self.inside or "disabled" in a:
            return
        if tag == "input" and a.get("name"):
            kind = a.get("type", "text")
            if kind in ("checkbox", "radio"):
                if "checked" in a:
                    self._add(a["name"], a.get("value", "on"))
            elif kind not in ("submit", "button", "file"):
                self._add(a["name"], a.get("value") or "")
        elif tag == "select":
            self.select = [a.get("name"), None, None]
        elif tag == "option" and self.select:
            value = a.get("value") or ""
            self.select[2] = value if self.select[2] is None else self.select[2]
            if "selected" in a:
                self.select[1] = value
        elif tag == "textarea":
            self.area = [a.get("name"), ""]

    def handle_data(self, data):
        if self.area:
            self.area[1] += data

    def handle_endtag(self, tag):
        if tag == "form":
            self.inside = False
        elif tag == "select" and self.select:
            name, chosen, first = self.select
            if name:
                self._add(name, chosen if chosen is not None else first or "")
            self.select = None
        elif tag == "textarea" and self.area:
            if self.area[0]:
                self._add(self.area[0], self.area[1])
            self.area = None

    def _add(self, name, value):
        self.data.setdefault(name, []).append(value)


def form_data(html: str, action: str) -> dict[str, list[str]]:
    """Champs envoyés par le premier formulaire visant ``action``."""
    parser = _Form(action)
    parser.feed(html)
    assert parser.found, f"formulaire absent : {action}"
    return parser.data
