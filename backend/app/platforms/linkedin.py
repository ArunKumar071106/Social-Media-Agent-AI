"""Real posts to a LinkedIn Page, through the Community Management API."""

import re
from datetime import datetime
from urllib.parse import quote, urlencode

import httpx

from app.config import get_settings
from app.platforms.base import Account, Numbers, Post, Published, PublishRejected
from app.platforms.specs import as_hashtag

# One permission to post as the Page, one to list Pages and read their statistics.
SCOPES = "w_organization_social rw_organization_admin"
RESERVED = re.compile(r"([\\|{}@\[\]()<>#*_~])")
HASHTAG = re.compile(r"(?<!\w)#(\w+)")
MAX_IMAGES = 20


class LinkedInError(Exception):
    pass


def escape(text: str) -> str:
    return RESERVED.sub(r"\\\1", text)


def hashtag(tag: str) -> str:
    return "{hashtag|\\#|" + escape(tag) + "}"


def commentary(content: dict) -> str:
    """LinkedIn's "little text". Unescaped brackets can silently cut a post short, so escape everything."""
    text, result, position = content["text"].strip(), "", 0
    for match in HASHTAG.finditer(text):
        result += escape(text[position : match.start()]) + hashtag(match[1])
        position = match.end()
    result += escape(text[position:])
    tags = [as_hashtag(t)[1:] for t in content.get("hashtags") or []]
    return result + ("\n\n" + " ".join(hashtag(t) for t in tags if t) if any(tags) else "")


def _message(response: httpx.Response) -> str:
    try:
        detail = response.json().get("message") or response.json().get("error_description") or ""
    except (ValueError, AttributeError):
        detail = ""
    return f"LinkedIn answered {response.status_code}. {detail}".strip()[:500]


def _client(token: str) -> httpx.Client:
    s = get_settings()
    return httpx.Client(
        base_url=s.linkedin_api_url,
        timeout=30,
        headers={
            "Authorization": f"Bearer {token}",
            "Linkedin-Version": s.linkedin_version,
            "X-Restli-Protocol-Version": "2.0.0",
        },
    )


class LinkedInAdapter:
    simulated = False

    def publish(self, post: Post, account: Account) -> Published:
        with _client(account.token) as http:
            body = {
                "author": account.id,
                "commentary": commentary(post.content),
                "visibility": "PUBLIC",
                "distribution": {
                    "feedDistribution": "MAIN_FEED",
                    "targetEntities": [],
                    "thirdPartyDistributionChannels": [],
                },
                "lifecycleState": "PUBLISHED",
                "isReshareDisabledByAuthor": False,
            }
            # Uploading an image publishes nothing, so any failure up to here is a clear "not posted".
            try:
                images = self._upload(http, post, account)
            except PublishRejected:
                raise
            except Exception as exc:
                raise PublishRejected(f"An image could not be uploaded, so nothing was posted. {exc}") from exc
            if len(images) == 1:
                body["content"] = {"media": images[0]}
            elif images:
                body["content"] = {"multiImage": {"images": images}}

            try:
                response = http.post("/rest/posts", json=body)
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                raise PublishRejected("LinkedIn could not be reached, so nothing was posted") from exc
            if response.status_code == 401:
                raise PublishRejected("LinkedIn no longer accepts this connection. Reconnect it on the Brand page.")
            if 400 <= response.status_code < 500 and response.status_code != 408:
                raise PublishRejected(_message(response))
            # Everything else, including a success without an ID, leaves the outcome unclear.
            urn = response.headers.get("x-restli-id", "")
            if response.status_code != 201 or not urn:
                raise LinkedInError(_message(response))
            return Published(external_id=urn, url=f"https://www.linkedin.com/feed/update/{urn}/")

    def _upload(self, http: httpx.Client, post: Post, account: Account) -> list[dict]:
        if len(post.media) > MAX_IMAGES:
            raise PublishRejected(f"LinkedIn allows up to {MAX_IMAGES} images")
        images = []
        for media in post.media:
            if media["content_type"] not in ("image/jpeg", "image/png"):
                raise PublishRejected("Only JPEG and PNG images can be posted to LinkedIn for now")
            data = post.load(media)
            start = http.post(
                "/rest/images",
                params={"action": "initializeUpload"},
                json={"initializeUploadRequest": {"owner": account.id}},
            )
            if start.status_code != 200:
                raise PublishRejected(_message(start))
            target = start.json()["value"]
            done = http.put(target["uploadUrl"], content=data, headers={"Content-Type": media["content_type"]})
            if done.status_code not in (200, 201):
                raise PublishRejected(_message(done))
            images.append({"id": target["image"], "altText": media.get("alt", "")})
        return images

    def metrics(self, platform: str, external_id: str, published_at: datetime, account: Account) -> Numbers:
        # Sources disagree on whether `ugcPosts` works. If it does not, this raises and the number stays empty.
        field = "ugcPosts" if ":ugcPost:" in external_id else "shares"
        organization, urn = quote(account.id, safe=""), quote(external_id, safe="")
        path = "/rest/organizationalEntityShareStatistics?q=organizationalEntity"
        with _client(account.token) as http:
            response = http.get(f"{path}&organizationalEntity={organization}&{field}=List({urn})")
        if response.status_code != 200:
            raise LinkedInError(_message(response))
        elements = response.json().get("elements") or []
        if not elements:  # LinkedIn leaves out posts that nobody has seen yet
            return Numbers()
        n = elements[0]["totalShareStatistics"]
        return Numbers(
            impressions=n.get("impressionCount", 0),
            likes=n.get("likeCount", 0),
            comments=n.get("commentCount", 0),
            shares=n.get("shareCount", 0),
            clicks=n.get("clickCount", 0),
        )


# --- Connecting a Page ---


def consent_url(redirect_uri: str, state: str) -> str:
    s = get_settings()
    query = {
        "response_type": "code",
        "client_id": s.linkedin_client_id,
        "redirect_uri": redirect_uri,
        "state": state,
        "scope": SCOPES,
    }
    return f"{s.linkedin_auth_url}/authorization?{urlencode(query)}"


def get_tokens(**grant: str) -> dict:
    s = get_settings()
    form = {**grant, "client_id": s.linkedin_client_id, "client_secret": s.linkedin_client_secret}
    response = httpx.post(f"{s.linkedin_auth_url}/accessToken", data=form, timeout=30)
    if response.status_code != 200:
        raise LinkedInError(_message(response))
    return response.json()


def administered_pages(token: str) -> list[dict]:
    query = {"q": "roleAssignee", "role": "ADMINISTRATOR", "state": "APPROVED", "count": 100}
    with _client(token) as http:
        response = http.get("/rest/organizationAcls", params=query)
        if response.status_code != 200:
            raise LinkedInError(_message(response))
        pages = []
        for element in response.json().get("elements") or []:
            urn = element.get("organization") or element.get("organizationTarget") or ""
            if not re.fullmatch(r"urn:li:organization:\d+", urn):
                continue
            number = urn.rsplit(":", 1)[1]
            page = http.get(f"/rest/organizations/{number}")
            name = page.json().get("localizedName") if page.status_code == 200 else None
            pages.append({"id": urn, "name": name or f"Page {number}"})
    return pages
