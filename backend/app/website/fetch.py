"""Opens public web pages, and nothing else.

People type the address, so every hop is looked up here, checked, and then opened by that exact IP address. A name
cannot point to a private machine, not even by changing between the check and the request.
"""

import ipaddress
import re
import socket
import time
from dataclasses import dataclass, field

import httpx

AGENT = "WebsiteAudit"
HEADERS = {"user-agent": f"{AGENT}/1.0", "accept": "text/html,application/xhtml+xml,*/*;q=0.5"}
MAX_BYTES = 2_000_000
MAX_HOPS = 5
PAGE_TIME = 20  # seconds for one page, with its redirects
# These addresses carry another address inside, which could be private.
TRANSLATED = [ipaddress.ip_network(n) for n in ("64:ff9b::/96", "64:ff9b:1::/48", "2002::/16", "2001::/32")]


class FetchError(Exception):
    """The message is shown to people."""


@dataclass
class Response:
    url: str
    status: int
    headers: httpx.Headers = field(default_factory=httpx.Headers)
    text: str = ""

    @property
    def is_page(self) -> bool:
        kind = self.headers.get("content-type", "").lower()
        return not kind or "html" in kind


def is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    if ip.version == 6:
        if ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        elif any(ip in network for network in TRANSLATED):
            return False
    return ip.is_global and not ip.is_multicast


def public_addresses(host: str, port: int) -> list[str]:
    try:
        found = {row[4][0] for row in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
    except (OSError, UnicodeError):
        raise FetchError(f"Could not find {host}. Check the spelling of the address.") from None
    if not found or not all(is_public(a) for a in found):
        raise FetchError(f"{host} is not a public website.")
    return sorted(found, key=lambda a: ":" in a)  # IPv4 first: containers often have no IPv6


def _decode(body: bytes, response: httpx.Response) -> str:
    named = response.charset_encoding
    if not named and (m := re.search(rb"<meta[^>]{0,200}charset=[\"']?([\w-]+)", body[:2048], re.I)):
        named = m[1].decode()
    try:
        return body.decode(named or "utf-8", errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")


def _open(http: httpx.Client, url: httpx.URL, address: str, deadline: float) -> Response:
    request = http.build_request("GET", url.copy_with(host=address), headers={"host": url.netloc.decode()})
    if url.scheme == "https":
        request.extensions["sni_hostname"] = url.raw_host.decode()  # the certificate must match the name
    response = http.send(request, stream=True)
    try:
        body = bytearray()
        for chunk in response.iter_bytes():  # as it arrives, so a slow page cannot dodge the time limit
            body += chunk
            if len(body) >= MAX_BYTES:
                break
            if time.monotonic() > deadline:
                raise FetchError(f"{url.host} took too long to send the page.")
        return Response(
            str(url),
            response.status_code,
            response.headers,
            _decode(bytes(body[:MAX_BYTES]), response).replace("\0", ""),
        )
    finally:
        response.close()


def fetch(http: httpx.Client, address: str) -> Response:
    """Follows redirects. Any status is returned; only a missing answer raises."""
    deadline = time.monotonic() + PAGE_TIME
    try:
        url = httpx.URL(address)
        for _ in range(MAX_HOPS + 1):
            if url.scheme not in ("http", "https") or not url.host or url.port not in (None, 80, 443):
                raise FetchError(f"{url} is not a normal web address.")
            url = url.copy_with(fragment=None, username=None, password=None)
            failure = None
            for ip in public_addresses(url.raw_host.decode().strip("[]"), url.port or 443)[:2]:
                try:
                    result = _open(http, url, ip, deadline)
                    break
                except httpx.ConnectError as exc:
                    failure = exc
            else:
                raise failure
            target = result.headers.get("location")
            if result.status not in (301, 302, 303, 307, 308) or not target:
                return result
            url = url.join(target)
            if time.monotonic() > deadline:
                raise FetchError(f"{url.host} took too long to answer.")
        raise FetchError(f"{address} redirects too many times.")
    except httpx.TimeoutException:
        raise FetchError(f"{url.host} did not answer in time.") from None
    except httpx.InvalidURL:
        raise FetchError("This page links or redirects to an address that does not work.") from None
    except httpx.HTTPError as exc:
        secure = "certificate" in str(exc).lower()
        why = "Its security certificate is not valid." if secure else "Check the address and that the site is online."
        raise FetchError(f"Could not open {url.host}. {why}") from None


def client() -> httpx.Client:
    # No proxy settings from the environment, because a proxy would look the name up again.
    return httpx.Client(headers=HEADERS, timeout=10, trust_env=False, follow_redirects=False)
