import http.server
import threading
import time
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select, update

from app.db import SessionLocal
from app.models import WebsiteAudit, now
from app.website import audit, fetch
from app.website.page import Page
from app.website.robots import Robots
from app.workers.tasks import recover
from tests.conftest import Person

WORDS = "Small teams plan useful software with clear steps and honest advice. "


def page(title, body="", head=""):
    return f"<html><head><title>{title}</title>{head}</head><body>{body}</body></html>"


GOOD_HEAD = (
    '<meta name="description" content="CodeDock helps small teams plan and build useful AI tools without waste.">'
    '<meta name="viewport" content="width=device-width">'
    '<script type="application/ld+json">{"@graph":[{"@type":"Organization","name":"CodeDock"}]}</script>'
)
GOOD_BODY = (
    "<h1>AI tools and productivity</h1><p>CodeDock builds AI tools for small teams.</p>"
    f"<h2>How long does it take?</h2><ul><li>Two weeks</li></ul><p>{WORDS * 5}</p><img src=a alt=''>"
)


@pytest.fixture
def web(monkeypatch):
    """A made-up internet: {address: text or (status, headers, text)}. Name lookups always say it is public."""
    sites, asked = {}, []

    def answer(request):
        url = f"{request.url.scheme}://{request.headers['host']}{request.url.raw_path.decode()}"
        assert request.url.host == "93.184.215.14"  # opened by the address that was checked
        asked.append(url)
        found = sites.get(url, (404, {}, "Not found"))
        if isinstance(found, Exception):
            raise found
        status, headers, text = found if isinstance(found, tuple) else (200, {}, found)
        return httpx.Response(status, headers={"content-type": "text/html"} | headers, content=text)

    monkeypatch.setattr(audit, "PAUSE", 0)
    monkeypatch.setattr(fetch, "public_addresses", lambda host, port: ["93.184.215.14"])
    monkeypatch.setattr(audit, "client", lambda: httpx.Client(transport=httpx.MockTransport(answer)))
    sites["asked"] = asked
    return sites


def checks(report):
    return {c["label"]: c for c in report["checks"]}


def test_a_good_site_gets_full_marks(web):
    links = '<a href="/about">About</a>'
    web["https://codedock.test/"] = page("CodeDock: AI tools for teams", GOOD_BODY + links, GOOD_HEAD)
    web["https://codedock.test/about"] = page("About the CodeDock team", GOOD_BODY, GOOD_HEAD)
    web["https://codedock.test/sitemap.xml"] = "<urlset><url><loc>https://codedock.test/about</loc></url></urlset>"
    report = audit.run("https://codedock.test/", "CodeDock", ["AI tools", "Productivity"])
    assert [c["label"] for c in report["checks"] if c["missed"]] == []
    assert {k: s["score"] for k, s in report["scores"].items()} == {"seo": 100, "aeo": 100, "geo": 100}
    assert len(report["pages"]) == 2


def test_a_weak_site_says_where_to_look(web):
    web["http://weak.test/"] = page("Home", '<div id="app"></div><img src=a><a href="/x">x</a><a href="/gone">y</a>')
    web["http://weak.test/x"] = (200, {"x-robots-tag": "noindex"}, page("Home"))
    web["http://weak.test/robots.txt"] = "User-agent: OAI-SearchBot\nUser-agent: PerplexityBot\nDisallow: /"
    report = audit.run("http://weak.test/", "Weak Co", ["Payroll"])
    found = checks(report)
    assert found["Pages may appear in search results"]["missed"] == ["http://weak.test/x"]
    assert found["Every page has its own title"]["passed"] == 0
    assert found["Pages that the site points to open without an error"]["missed"] == [
        "http://weak.test/gone (Error 404)"
    ]
    assert found["At least 50 words without JavaScript"]["passed"] == 0
    assert found["AI search tools may read the site"]["passed"] == 1
    assert found["Your main topics appear in a title or heading"]["missed"] == ["Payroll"]
    assert found["Images have alt text"]["of"] == 1  # pages without images do not count
    assert not any("sections" in label for label in found)  # no long pages
    assert all(s["score"] < 50 for s in report["scores"].values())


def test_it_stays_on_the_site_and_within_the_limit(web):
    links = "".join(f'<a href="/p{n}">{n}</a>' for n in range(30))
    extra = (
        '<a href="https://other.test/">o</a><a href="/file.pdf">f</a><a href="mailto:a@b.c">m</a>'
        '<a href="/?q=1">q</a>'
        '<a href="//[bad">b</a><a href="https://www.big.test/#top">home</a><a href="/away">a</a>'
        '<a href="/slash">s</a>'
    )
    web["https://big.test/"] = (301, {"location": "https://www.big.test/"}, "")
    web["https://www.big.test/"] = page("Big", extra + links)
    web["https://www.big.test/away"] = (302, {"location": "https://other.test/"}, "")
    web["https://www.big.test/slash"] = (301, {"location": "/slash/"}, "")
    web["https://www.big.test/slash/"] = page("Slash")
    web |= {f"https://www.big.test/p{n}": page(f"Page {n}") for n in range(30)}
    report = audit.run("https://big.test/", "Big", [])
    addresses = [p["url"] for p in report["pages"]]
    assert len(addresses) == audit.MAX_PAGES and addresses[0] == "https://www.big.test/"
    assert "https://www.big.test/slash/" in addresses
    assert all("www.big.test" in a for a in addresses) and len(set(addresses)) == len(addresses)
    assert not any("pdf" in a or "q=1" in a for a in web["asked"])


def test_robots_txt_is_followed(web):
    web["https://a.test/"] = page("A", '<a href="/private/x">x</a>')
    web["https://a.test/robots.txt"] = "User-agent: *\nDisallow: /private"
    assert audit.run("https://a.test/", "A", [])["skipped"] == 1
    assert "https://a.test/private/x" not in web["asked"]
    web["https://a.test/robots.txt"] = "User-agent: *\nDisallow: /"
    with pytest.raises(fetch.FetchError, match="stay away"):
        audit.run("https://a.test/", "A", [])
    web["https://a.test/robots.txt"] = (503, {}, "")
    with pytest.raises(fetch.FetchError, match="error 503"):
        audit.run("https://a.test/", "A", [])


def test_robots_rules():
    r = Robots(
        "User-agent: a\nUser-agent: b\nDisallow: /x\nAllow: /x/ok\n\nUser-agent: *\nDisallow: /*.pdf$\nDisallow:\n"
        "Sitemap: https://s.test/map.xml"
    )
    assert not r.allows("A", "https://s.test/x/1") and r.allows("b", "https://s.test/x/ok/1")
    assert r.allows("a", "https://s.test/f.pdf") and not r.allows("other", "https://s.test/f.pdf")
    assert r.allows("other", "https://s.test/f.pdf?x") and r.sitemaps == ["https://s.test/map.xml"]
    started = time.monotonic()
    Robots("User-agent: *\nDisallow: /" + "*a" * 200 + "b").allows("x", "https://s.test/" + "a" * 5000)
    assert time.monotonic() - started < 1


def test_reading_a_page():
    p = Page(
        "<title>One &amp; two</title><svg><title>icon</title></svg><style>p{}</style><p>First<br>line<p>Second"
        '<h2>Why <b>us</b>?</h2><script>var a="<p>no</p>"</script><noscript>Turn it on</noscript>'
        '<script type="application/ld+json">{bad</script><svg/><td>cell<td>next'
    )
    assert p.title == "One & two"
    assert p.paragraphs == ["First line", "Second"] and p.headings == [("h2", "Why us?")]
    assert p.text == "First line Second Why us? cell next"


@pytest.mark.parametrize(
    "address",
    "127.0.0.1 10.0.0.5 172.18.0.2 192.168.1.1 169.254.169.254 100.64.0.1 0.0.0.0 224.0.0.1 ::1 fd00::1 fe80::1 "
    "::ffff:10.0.0.1 64:ff9b::a00:1 2002:a00:1::".split(),
)
def test_private_addresses_are_refused(address):
    assert not fetch.is_public(address)
    host = f"[{address}]" if ":" in address else address
    with fetch.client() as http, pytest.raises(fetch.FetchError, match="not a public website"):
        fetch.fetch(http, f"http://{host}/")


def test_public_addresses_are_allowed():
    assert fetch.is_public("93.184.215.14") and fetch.is_public("2606:4700::1111")


def test_a_name_or_redirect_cannot_lead_inside(monkeypatch):
    table = {"public.test": ["93.184.215.14"], "inside.test": ["10.0.0.5"], "mixed.test": ["93.184.215.14", "::1"]}
    look_up = lambda host, port, **_: [(0, 0, 0, "", (a, port)) for a in table[host]]  # noqa: E731
    monkeypatch.setattr(fetch.socket, "getaddrinfo", look_up)
    opened = []

    def answer(request):
        opened.append(request.url.host)
        return httpx.Response(302, headers={"location": request.url.params.get("to", "/")})

    with httpx.Client(transport=httpx.MockTransport(answer)) as http:
        for bad in ("http://inside.test/", "http://mixed.test/"):
            with pytest.raises(fetch.FetchError, match="not a public website"):
                fetch.fetch(http, bad)
        assert opened == []
        with pytest.raises(fetch.FetchError, match="inside.test is not a public website"):
            fetch.fetch(http, "http://public.test/?to=http://inside.test/")
        for odd in ("file:///etc/passwd", "http://public.test:5432/", "ftp://public.test/"):
            with pytest.raises(fetch.FetchError, match="not a normal web address"):
                fetch.fetch(http, f"http://public.test/?to={odd}")
        with pytest.raises(fetch.FetchError, match="too many times"):
            fetch.fetch(http, "http://public.test/?to=/")
    assert set(opened) == {"93.184.215.14"}


def test_big_and_slow_pages_are_cut_off():
    """Over a real connection, because that is where these limits work."""

    class Endless(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            try:
                while True:
                    self.wfile.write(b"a" * (100 if "slow" in self.path else 100_000))
                    time.sleep(0.05 if "slow" in self.path else 0)
            except OSError:
                pass

        def log_message(self, *_):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Endless)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://site.test:{server.server_port}"
    try:
        with fetch.client() as web:
            whole = fetch._open(web, httpx.URL(f"{base}/big"), "127.0.0.1", time.monotonic() + 10)
            assert len(whole.text) == fetch.MAX_BYTES
            started = time.monotonic()
            with pytest.raises(fetch.FetchError, match="too long"):
                fetch._open(web, httpx.URL(f"{base}/slow"), "127.0.0.1", time.monotonic() + 0.5)
            assert time.monotonic() - started < 3
    finally:
        server.shutdown()


# Through the app


def start(world, url="codedock.test", person=None):
    return (person or world.owner).post(f"/api/brands/{world.brand_id}/website", json={"url": url})


def saved(world):
    return world.owner.get(f"/api/brands/{world.brand_id}/website").json()


def test_audits_run_in_the_background_and_show_progress(world, web):
    assert saved(world) == {"running": False, "error": "", "audit": None, "before": None}
    web["https://codedock.test"] = web["https://codedock.test/"] = page("Home", "a\0b")
    assert start(world).json()["running"] is True
    assert start(world).status_code == 409
    world.work()
    first = saved(world)
    assert first["running"] is False and first["audit"]["url"] == "https://codedock.test" and first["before"] is None
    web["https://codedock.test"] = web["https://codedock.test/"] = page("CodeDock AI tools", GOOD_BODY, GOOD_HEAD)
    start(world)
    world.work()
    second = saved(world)
    assert second["before"]["scores"]["geo"] < second["audit"]["scores"]["geo"]["score"]
    start(world, "https://missing.test/")
    world.work()
    failed = saved(world)
    assert "error 404" in failed["error"] and failed["audit"] == second["audit"]  # the last good one stays
    for _ in range(6):
        start(world)
        world.work()
    with SessionLocal() as db:
        assert len(db.scalars(select(WebsiteAudit)).all()) == 5


def test_a_crash_does_not_leave_it_running(world, web):
    web["https://codedock.test"] = web["https://codedock.test/"] = ValueError("secret detail")
    start(world)
    world.work()
    assert saved(world)["error"].startswith("Something went wrong") and not saved(world)["running"]


def test_a_lost_worker_does_not_leave_it_running(world):
    start(world)
    world.queue.clear()
    with SessionLocal() as db:
        old = now() - timedelta(minutes=11)
        db.execute(update(WebsiteAudit).where(WebsiteAudit.status == "running").values(created_at=old))
        db.commit()
    recover()
    assert "stopped before it finished" in saved(world)["error"]


def test_who_can_audit(world):
    viewer = world.join("viewer@example.com", "viewer")
    stranger = Person("stranger@example.com")
    assert start(world, person=viewer).status_code == 403
    assert start(world, person=stranger).status_code == 404
    path = f"/api/brands/{world.brand_id}/website"
    assert viewer.get(path).status_code == 200 and stranger.get(path).status_code == 404
    for bad in ("localhost", "ftp://a.com", "https://u:p@a.com", ""):
        assert start(world, bad).status_code == 422
