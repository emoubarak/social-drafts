"""Publishing a text post through the official X API (pay per use), for accounts with "x_publisher": "api".

POST https://api.x.com/2/tweets with an OAuth 2.0 user token (authorization code with PKCE, scopes tweet.read,
tweet.write, users.read, offline.access), https://docs.x.com/x-api/posts/create-post. The app's client id comes from
the secrets file; the tokens of each account are kept in <instance>/x-tokens/<account>.json, mode 600.
"""
import base64, hashlib, json, os, secrets, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path

import common

API = "https://api.x.com/2/tweets"
TOKEN = "https://api.x.com/2/oauth2/token"
AUTHORIZE = "https://x.com/i/oauth2/authorize"
SCOPES = "tweet.read tweet.write users.read offline.access"
# Answers that say the post was not created. Anything else that is not a success leaves the outcome unknown.
REFUSED = (400, 401, 402, 403, 404, 429)


class NotPosted(Exception):
    """X did not create the post: it may be tried again."""


class Unknown(Exception):
    """The post may or may not exist: never tried again without a person."""


def redirect_uri() -> str:
    return os.environ.get("X_REDIRECT_URI") or "http://127.0.0.1:8501/callback"


def token_file(account: str) -> Path:
    return common.HOME / "x-tokens" / f"{account}.json"


def save_tokens(account: str, answer: dict, previous: str = "") -> dict:
    tokens = {"access_token": answer["access_token"], "refresh_token": answer.get("refresh_token") or previous,
              "expires_at": time.time() + float(answer.get("expires_in", 7200))}
    path = token_file(account)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump(tokens, f)
    tmp.replace(path)
    return tokens


def client_id() -> str:
    if not os.environ.get("X_CLIENT_ID"):
        raise NotPosted("X_CLIENT_ID is not set (secrets file)")
    return os.environ["X_CLIENT_ID"]


def token_request(fields: dict) -> dict:
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    secret = os.environ.get("X_CLIENT_SECRET")   # confidential apps only
    if secret:
        basic = base64.b64encode(f"{client_id()}:{secret}".encode()).decode()
        headers["Authorization"] = f"Basic {basic}"
    body = urllib.parse.urlencode({**fields, "client_id": client_id()}).encode()
    with urllib.request.urlopen(urllib.request.Request(TOKEN, body, headers), timeout=30) as r:
        return json.load(r)


def access_token(account: str) -> str:
    """A valid access token, refreshed when it is about to expire. Call under the account's lock."""
    try:
        tokens = json.loads(token_file(account).read_text())
    except (OSError, ValueError):
        raise NotPosted(f"not connected to X: run social-drafts x-login {account}") from None
    if tokens["expires_at"] - 120 > time.time():
        return tokens["access_token"]
    try:
        answer = token_request({"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"]})
        return save_tokens(account, answer, tokens["refresh_token"])["access_token"]
    except (OSError, ValueError, KeyError) as error:   # nothing was posted: the post can wait
        raise NotPosted(f"X token refresh failed ({type(error).__name__}): run social-drafts x-login {account}") from None


def login_url(state: str, verifier: str) -> str:
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    return AUTHORIZE + "?" + urllib.parse.urlencode({
        "response_type": "code", "client_id": client_id(), "redirect_uri": redirect_uri(), "scope": SCOPES,
        "state": state, "code_challenge": challenge, "code_challenge_method": "S256"}, quote_via=urllib.parse.quote)


def login(account: str, ask=input, show=print) -> None:
    """Connects one X account: the person opens the address, accepts, and pastes back the address they land on."""
    try:
        state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(64)
        show("Open this address in a browser logged in to the X account, and accept:\n\n" + login_url(state, verifier))
        landed = ask("\nThe browser then shows an address starting with the redirect URI (the page itself may fail to "
                     "load). Paste it here within 30 seconds: ").strip()
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(landed).query)
        if query.get("state", [""])[0] != state or not query.get("code"):
            raise common.Refused("that address does not answer this request (state or code missing)")
        answer = token_request({"grant_type": "authorization_code", "code": query["code"][0],
                                "redirect_uri": redirect_uri(), "code_verifier": verifier})
        if not answer.get("refresh_token"):
            raise common.Refused("X gave no refresh token: the app needs the offline.access scope")
        save_tokens(account, answer)
    except NotPosted as error:
        raise common.Refused(str(error)) from None
    except (OSError, ValueError, KeyError) as error:
        raise common.Refused(f"X did not give a token ({type(error).__name__}: {error})") from None


def post(account: str, text: str, key: str) -> str:
    """Creates the post and returns its id. `key` identifies this content, sent as Idempotency-Key."""
    token = access_token(account)
    request = urllib.request.Request(API, json.dumps({"text": text}).encode(),
                                     {"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                                      "Idempotency-Key": key})
    try:
        with urllib.request.urlopen(request, timeout=60) as r:
            ident = json.load(r)["data"]["id"]
    except urllib.error.HTTPError as error:
        detail = error.read(300).decode(errors="replace")
        error.close()
        # "duplicate" says the text is already on X: it may be this very post
        if error.code in REFUSED and "duplicate" not in detail.lower():
            raise NotPosted(f"X refused ({error.code}): {detail}") from None
        raise Unknown(f"X answered {error.code}: {detail}") from None
    except Exception as error:
        raise Unknown(f"no usable answer from X ({type(error).__name__})") from None
    return str(ident)
