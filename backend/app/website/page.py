"""Reads the parts of a page that search engines and AI assistants use, from the HTML alone."""

import json
from html.parser import HTMLParser

HIDDEN = {"script", "style", "noscript", "template", "svg", "iframe", "textarea", "select"}
BLOCKS = set(
    "address article aside blockquote br dd div dl dt fieldset figcaption figure footer form h1 h2 h3 h4 h5 h6 "
    "header hr li main nav ol p pre section table td th tr ul".split()
)
HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}


class Page(HTMLParser):
    def __init__(self, html: str):
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.meta: dict[str, str] = {}
        self.headings: list[tuple[str, str]] = []
        self.paragraphs: list[str] = []
        self.links: list[str] = []
        self.images = self.images_without_alt = 0
        self.lists = 0
        self.structured: set[str] = set()
        self._text: list[str] = []
        self._hidden: list[str] = []
        self._catch: tuple[str, list[str]] | None = None
        self._json: list[str] | None = None
        self._in_title = False
        self._title_done = False
        self.feed(html)
        self.close()
        self._keep()
        self.title = " ".join(self.title.split())
        self.text = " ".join("".join(self._text).split())

    def _keep(self) -> None:
        if self._catch:
            tag, parts = self._catch
            words = " ".join("".join(parts).split())
            if words:
                if tag == "p":
                    self.paragraphs.append(words)
                else:
                    self.headings.append((tag, words))
        self._catch = None

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        if tag in HIDDEN:
            if tag == "script" and a.get("type", "").strip().lower() == "application/ld+json":
                self._json = []
            self._hidden.append(tag)
            return
        if self._hidden:
            return
        if tag == "title":
            self._in_title = not self._title_done
        elif tag == "meta":
            name = (a.get("name") or a.get("property", "")).strip().lower()
            self.meta.setdefault(name, " ".join(a.get("content", "").split()))
        elif tag == "a" and a.get("href"):
            self.links.append(a["href"].strip())
        elif tag == "img":
            self.images += 1
            self.images_without_alt += "alt" not in a
        elif tag in ("ol", "ul", "table"):
            self.lists += 1
        if tag in BLOCKS:
            self._text.append(" ")
        if tag == "p" or tag in HEADINGS:
            self._keep()
            self._catch = (tag, [])
        elif self._catch and tag in BLOCKS:
            self._catch[1].append(" ")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag == "svg":  # the only one of these that can close itself
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if self._hidden:
            if tag in self._hidden:
                del self._hidden[self._hidden.index(tag) :]
                if tag == "script" and self._json is not None:
                    self._read_structured("".join(self._json))
                    self._json = None
            return
        if tag == "title":
            self._title_done = self._title_done or self._in_title
            self._in_title = False
        if tag in BLOCKS:
            self._text.append(" ")
        if self._catch and tag == self._catch[0]:
            self._keep()

    def handle_data(self, data):
        if self._json is not None:
            self._json.append(data)
        elif self._hidden:
            return
        elif self._in_title:
            self.title += data
        else:
            self._text.append(data)
            if self._catch:
                self._catch[1].append(data)

    def _read_structured(self, text: str) -> None:
        try:
            waiting = [json.loads(text)]
        except (ValueError, RecursionError):
            return
        while waiting:
            node = waiting.pop()
            if isinstance(node, list):
                waiting += node
            elif isinstance(node, dict):
                kinds = node.get("@type", [])
                self.structured |= {str(k) for k in (kinds if isinstance(kinds, list) else [kinds])}
                waiting += [v for v in node.values() if isinstance(v, dict | list)]
