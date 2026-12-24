"""Opens up to 10 pages of a website and compares them with a fixed checklist."""

import re
import time
from collections import Counter
from collections.abc import Callable
from html import unescape
from urllib.parse import urljoin, urlsplit

from app.agents.visibility import SKILLS, mentions, words
from app.website.fetch import AGENT, FetchError, Response, client, fetch
from app.website.page import Page
from app.website.robots import Robots

MAX_PAGES = 10
TOTAL_TIME = 100  # seconds
PAUSE = 0.5  # between pages, to be gentle with small servers
LONG_PAGE = 300  # words
READABLE = 50
# Crawlers that let AI assistants find and quote a page. Crawlers that collect training data are left out,
# because blocking those is a fair choice and does not hide the site.
AI_CRAWLERS = {"OAI-SearchBot": "ChatGPT", "Claude-SearchBot": "Claude", "PerplexityBot": "Perplexity"}
COMPANY = {"Organization", "Corporation", "LocalBusiness", "ProfessionalService", "OnlineBusiness", "Person"}
NOT_PAGES = re.compile(r"\.(?!html?$|php$|aspx?$|jsp$)[a-z0-9]{2,5}$", re.I)


def _site(url: str) -> str:
    return (urlsplit(url).hostname or "").removeprefix("www.")


def _clean(url: str) -> str:
    return url.split("#")[0]


def _candidates(base: str, links: list[str]) -> list[str]:
    result = []
    for link in links:
        try:
            url = _clean(urljoin(base, link))
            parts = urlsplit(url)
            same = parts.scheme in ("http", "https") and _site(url) == _site(base)
        except ValueError:
            continue
        if same and not parts.query and not NOT_PAGES.search(parts.path) and len(url) <= 500:
            result.append(url)
    return result


class Audit:
    def __init__(self, brand: str, topics: list[str]):
        self.brand, self.topics = brand, topics
        self.pages: list[tuple[Response, Page]] = []
        self.broken: list[tuple[str, str]] = []
        self.skipped = 0
        self.checks: list[dict] = []

    # Reading

    def read(self, start: str) -> None:
        deadline = time.monotonic() + TOTAL_TIME
        with client() as http:
            home = fetch(http, start)
            base = home.url
            self.robots = self._robots(http, base)
            if not self.robots.allows(AGENT, base):
                raise FetchError(
                    f"The site's robots.txt asks tools like this one to stay away. To audit it, allow {AGENT} there."
                )
            if home.status >= 400:
                why = " The site may block tools like this one." if home.status in (401, 403, 429) else ""
                raise FetchError(
                    f"{_site(base)} answered with error {home.status}, so nothing could be checked.{why}"
                )
            if not home.is_page:
                raise FetchError("This address is a file, not a web page.")
            self._add(home)
            in_sitemap = self._sitemap(http, base)
            self.has_sitemap = bool(in_sitemap)
            queue = dict.fromkeys(_candidates(base, self.pages[0][1].links + in_sitemap))
            seen = {self._key(start), self._key(base)}
            for url in queue:
                if len(self.pages) + len(self.broken) >= MAX_PAGES or time.monotonic() > deadline:
                    break
                if self._key(url) in seen:
                    continue
                seen.add(self._key(url))
                if not self.robots.allows(AGENT, url):
                    self.skipped += 1
                    continue
                time.sleep(PAUSE)
                try:
                    answer = fetch(http, url)
                except FetchError as exc:
                    self.broken.append((url, str(exc)))
                    continue
                if _site(answer.url) != _site(base):
                    continue  # other sites often refuse tools, which says nothing about this one
                if answer.status >= 400:
                    self.broken.append((url, f"Error {answer.status}"))
                elif answer.is_page:
                    landed = self._key(answer.url)
                    if landed == self._key(url) or landed not in seen:
                        self._add(answer)
                    seen.add(landed)

    @staticmethod
    def _key(url: str) -> str:
        parts = urlsplit(_clean(url))
        return _site(url) + parts.path.rstrip("/") + "?" + parts.query

    def _add(self, answer: Response) -> None:
        self.pages.append((answer, Page(answer.text)))

    def _robots(self, http, base: str) -> Robots:
        answer = fetch(http, urljoin(base, "/robots.txt"))
        if answer.status >= 500:
            raise FetchError(
                f"The site's robots.txt answered with error {answer.status}. Search engines may stop reading a site "
                "when that happens, so fix this first."
            )
        return Robots(answer.text if answer.status < 400 else "")

    def _sitemap(self, http, base: str) -> list[str]:
        for address in [*self.robots.sitemaps[:2], urljoin(base, "/sitemap.xml")]:
            for _ in range(2):  # a sitemap can be a list of sitemaps
                try:
                    answer = fetch(http, urljoin(base, address))
                except FetchError:
                    break
                found = [unescape(u.strip()) for u in re.findall(r"<loc>([^<]{1,2000})</loc>", answer.text)[:500]]
                if answer.status >= 400 or not found:
                    break
                if "<sitemapindex" not in answer.text:
                    return found
                address = found[0]
        return []

    # Checking

    def _check(self, skill: str, points: int, label: str, fix: str, results: list[tuple[str, bool]]) -> None:
        """`results` says for each page, topic or crawler if it passes. An empty list means it does not apply."""
        if results:
            missed = [name for name, ok in results if not ok]
            row = {"skill": skill, "points": points, "label": label, "fix": fix}
            self.checks.append(row | {"of": len(results), "passed": len(results) - len(missed), "missed": missed})

    def _each(
        self, skill: str, points: int, label: str, fix: str, test: Callable[[Page], bool], only=lambda page: True
    ) -> None:
        self._check(skill, points, label, fix, [(a.url, bool(test(p))) for a, p in self.pages if only(p)])

    def check(self) -> None:
        home, first = self.pages[0]
        all_pages = [p for _, p in self.pages]
        titles = Counter(p.title.casefold() for p in all_pages)

        self._check(
            "seo",
            20,
            "Pages may appear in search results",
            "Remove the noindex setting, unless you hide the page on purpose.",
            [(a.url, not _noindex(a, p)) for a, p in self.pages],
        )
        self._check(
            "seo",
            10,
            "The site uses a secure address (https)",
            "Turn on HTTPS at your hosting company and redirect http addresses to it.",
            [(home.url, home.url.startswith("https://"))],
        )
        self._check(
            "seo",
            10,
            "Pages that the site points to open without an error",
            "Correct the link, or redirect the old address to a page that works.",
            [(a.url, True) for a, _ in self.pages] + [(f"{url} ({why})", False) for url, why in self.broken],
        )
        self._each(
            "seo",
            15,
            "Title of 10 to 60 characters",
            "Write a title that says what the page offers. Longer titles are often cut off.",
            lambda p: 10 <= len(p.title) <= 60,
        )
        if len(all_pages) > 1:
            self._each(
                "seo",
                10,
                "Every page has its own title",
                "Give each page a different title, so people and search engines can tell them apart.",
                lambda p: titles[p.title.casefold()] == 1,
            )
        self._each(
            "seo",
            10,
            "Description of 50 to 160 characters",
            "Add a meta description: one or two sentences that make people want to open the page.",
            lambda p: 50 <= len(p.meta.get("description", "")) <= 160,
        )
        self._each(
            "seo",
            10,
            "One main heading (H1)",
            "Use one H1 heading that says what the page is about.",
            lambda p: sum(tag == "h1" for tag, _ in p.headings) == 1,
        )
        self._each(
            "seo",
            10,
            "Fits phone screens",
            'Add <meta name="viewport" content="width=device-width, initial-scale=1"> to the page.',
            lambda p: "width" in p.meta.get("viewport", ""),
        )
        self._each(
            "seo",
            5,
            "Images have alt text",
            'Describe each image in its alt text. Use alt="" for pure decoration.',
            lambda p: not p.images_without_alt,
            only=lambda p: p.images,
        )
        self._check(
            "seo",
            5,
            "The site has a sitemap",
            "Publish /sitemap.xml with your pages. Most website tools can create it.",
            [("sitemap.xml", self.has_sitemap)],
        )
        topics = [(t, any(_covers(p, t) for p in all_pages)) for t in self.topics[:10]]
        self._check(
            "seo",
            15,
            "Your main topics appear in a title or heading",
            "Give each topic its own page or section, with the topic in the heading.",
            topics,
        )

        self._each(
            "aeo",
            30,
            "First paragraph has 50 words or fewer",
            "Open with a short paragraph that says what the page is about and answers the main question.",
            lambda p: p.paragraphs and len(words(_opening(p))) <= 50,
        )
        self._each(
            "aeo",
            20,
            f"Pages over {LONG_PAGE} words have sections",
            "Split long pages with at least two H2 or H3 headings.",
            lambda p: sum(tag in ("h2", "h3") for tag, _ in p.headings) >= 2,
            only=lambda p: len(words(p.text)) > LONG_PAGE,
        )
        asks = any(re.search(r"[?？]", text) for p in all_pages for _, text in p.headings)
        self._check(
            "aeo",
            30,
            "A page answers a question in its headings",
            'Use a customer\'s question as a heading, such as "How long does a project take?", and answer it below.',
            [("The pages that were read", asks)],
        )
        self._check(
            "aeo",
            20,
            "A page uses lists or tables",
            "Show steps, features or prices as a list or table, so they are easy to quote.",
            [("The pages that were read", any(p.lists for p in all_pages))],
        )

        self._each(
            "geo",
            25,
            f"At least {READABLE} words without JavaScript",
            "Many AI crawlers do not run JavaScript. Ask your developer to put the text in the page's HTML.",
            lambda p: len(words(p.text)) >= READABLE,
        )
        self._check(
            "geo",
            25,
            "AI search tools may read the site",
            "Allow these crawlers in robots.txt if you want AI assistants to find and mention you.",
            [(f"{bot} ({who})", self.robots.allows(bot, home.url)) for bot, who in AI_CRAWLERS.items()],
        )
        self._check(
            "geo",
            20,
            f"The first page names {self.brand}",
            "Say in plain text who you are and what you do.",
            [(home.url, mentions(f"{first.title} {first.text}", self.brand))],
        )
        self._check(
            "geo",
            15,
            "The company is described in structured data",
            "Add Organization data (schema.org, JSON-LD) with your name, logo and profile links.",
            [("The pages that were read", any(p.structured & COMPANY for p in all_pages))],
        )
        links = [link.casefold() for p in all_pages for link in p.links]
        self._check(
            "geo",
            15,
            "There is an About or Contact page",
            "Link to a page that says who is behind the site and how to reach you.",
            [("The pages that were read", any(re.search(r"about|contact|company|team", link) for link in links))],
        )

    def report(self) -> dict:
        scores = {}
        for key, skill in SKILLS.items():
            rows = [c for c in self.checks if c["skill"] == key]
            earned = sum(c["points"] * c["passed"] / c["of"] for c in rows)
            scores[key] = {"label": skill.NAME, "score": round(100 * earned / sum(c["points"] for c in rows))}
        return {
            "scores": scores,
            "checks": self.checks,
            "pages": [{"url": a.url, "title": p.title[:200]} for a, p in self.pages],
            "skipped": self.skipped,
        }


def _noindex(answer: Response, page: Page) -> bool:
    rules = f"{page.meta.get('robots', '')},{page.meta.get('googlebot', '')},{answer.headers.get('x-robots-tag', '')}"
    return bool({"noindex", "none"} & set(re.split(r"[\s,:]+", rules.lower())))


def _covers(page: Page, topic: str) -> bool:
    return any(mentions(text, topic) for text in [page.title, *(text for _, text in page.headings)])


def _opening(page: Page) -> str:
    """The first real paragraph. Very short ones are usually labels or buttons."""
    return next((p for p in page.paragraphs if len(words(p)) >= 5), page.paragraphs[0])


def run(url: str, brand: str, topics: list[str]) -> dict:
    audit = Audit(brand, topics)
    audit.read(url)
    audit.check()
    return audit.report()
