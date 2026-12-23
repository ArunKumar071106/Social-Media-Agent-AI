"""A stand-in for LinkedIn. Strict about headers, and never contacts the real thing.

Run it for the browser test with: uvicorn tests.fake_linkedin:app --port 9100
"""

import asyncio
import re
from urllib.parse import quote

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse

app = FastAPI()
PAGE = "urn:li:organization:123"
ORIGIN = "http://localhost:9100"


class State:
    posts: list[dict] = []
    uploads: dict[str, bytes] = {}
    token_requests: list[dict] = []
    mode = "ok"
    origin = ORIGIN


def denied(request: Request) -> Response | None:
    h = request.headers
    if h.get("authorization") != "Bearer good-token":
        return JSONResponse({"message": "Invalid access token"}, 401)
    if not re.fullmatch(r"\d{6}", h.get("linkedin-version", "")) or h.get("x-restli-protocol-version") != "2.0.0":
        return JSONResponse({"message": "Missing version header"}, 400)
    return None


@app.get("/oauth/v2/authorization")
def authorize(redirect_uri: str, state: str, scope: str):
    assert scope == "w_organization_social rw_organization_admin"
    return RedirectResponse(f"{redirect_uri}?code=good-code&state={quote(state)}")


@app.post("/oauth/v2/accessToken")
async def token(request: Request):
    form = dict(await request.form())
    State.token_requests.append(form)
    if form.get("client_secret") != "app-secret" or form.get("code", "good-code") != "good-code":
        return JSONResponse({"error_description": "bad code"}, 400)
    return {"access_token": "good-token", "expires_in": 5184000, "refresh_token": "refresh-me"}


@app.get("/rest/organizationAcls")
def acls(request: Request):
    return denied(request) or {"elements": [{"organization": PAGE, "role": "ADMINISTRATOR", "state": "APPROVED"}]}


@app.get("/rest/organizations/{number}")
def organization(number: str, request: Request):
    return denied(request) or {"localizedName": "CodeDock Test Page"}


@app.post("/rest/images")
async def images(request: Request):
    if bad := denied(request):
        return bad
    assert (await request.json())["initializeUploadRequest"]["owner"] == PAGE
    n = len(State.uploads) + 1
    return {"value": {"uploadUrl": f"{State.origin}/upload/{n}", "image": f"urn:li:image:{n}"}}


@app.put("/upload/{n}")
async def upload(n: str, request: Request):
    if State.mode == "upload_fails":
        return Response(status_code=500)
    State.uploads[f"urn:li:image:{n}"] = await request.body()
    return Response(status_code=201)


@app.post("/rest/posts")
async def posts(request: Request):
    if bad := denied(request):
        return bad
    if State.mode == "refuse":
        return JSONResponse({"message": "Not enough permissions"}, 403)
    State.posts.append(await request.json())  # from here on it is live, whatever we answer
    if State.mode == "error_after_posting":
        return Response(status_code=502)
    if State.mode == "slow":
        await asyncio.sleep(2)
    return Response(status_code=201, headers={"x-restli-id": f"urn:li:share:{len(State.posts)}"})


@app.get("/rest/organizationalEntityShareStatistics")
def statistics(request: Request, shares: str = ""):
    if bad := denied(request):
        return bad
    assert "shares=List(urn%3Ali%3Ashare%3A" in str(request.url), "IDs must be encoded inside List()"
    if shares.endswith(":2)"):
        return {"elements": []}
    numbers = {"impressionCount": 200, "likeCount": 8, "commentCount": 1, "shareCount": 1, "clickCount": 10}
    return {"elements": [{"totalShareStatistics": numbers}]}


@app.get("/_posts")
def seen():
    return State.posts
