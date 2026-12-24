"""robots.txt rules (RFC 9309). Python's own parser ignores wildcards and the longest-match rule."""

import re
from urllib.parse import urlsplit


class Robots:
    def __init__(self, text: str = ""):
        self.sitemaps: list[str] = []
        self.groups: dict[str, list[tuple[bool, str]]] = {}
        agents: list[str] = []
        in_rules = False
        for line in text.lstrip("\ufeff").splitlines()[:5000]:
            key, _, value = line.split("#")[0].partition(":")
            key, value = key.strip().lower(), value.strip()
            if key == "user-agent":
                if in_rules:
                    agents, in_rules = [], False
                agents.append(value.lower())
                self.groups.setdefault(value.lower(), [])
            elif key in ("allow", "disallow"):
                in_rules = True
                if value:
                    for agent in agents:
                        self.groups[agent].append((key == "allow", value[:500]))
            elif key == "sitemap" and value:
                self.sitemaps.append(value)

    def allows(self, agent: str, url: str) -> bool:
        parts = urlsplit(url)
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        rules = self.groups.get(agent.lower(), self.groups.get("*", []))
        best = max(((len(rule), allow) for allow, rule in rules if _matches(rule, path)), default=(0, True))
        return best[1]


def _matches(rule: str, path: str) -> bool:
    end = rule.endswith("$")
    parts = re.sub(r"\*+", "*", rule.rstrip("$") if end else rule).split("*")
    if not path.startswith(parts[0]):
        return False
    at = len(parts[0])
    for part in parts[1:]:  # each piece at its first place, so a long rule cannot take long
        found = path.find(part, at)
        if found < 0:
            return False
        at = found + len(part)
    return not end or at == len(path) or (len(parts) > 1 and path.endswith(parts[-1]))
