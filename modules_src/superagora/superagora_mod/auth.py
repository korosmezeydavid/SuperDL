#!/usr/bin/env python3
"""Minimal native sign-in probe (Authorization Code + PKCE S256, public client).

ID tokens stay in memory. Refresh-token storage is handled by session.py.
"""
import base64
import hashlib
import http.server
import json
import secrets
import threading
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

try:
    from ._vendor import jwt
except ModuleNotFoundError as exc:
    if exc.name != f'{__package__}._vendor':
        raise
    import jwt

HOST = "127.0.0.1"
PORT = 8765
CALLBACK_PATH = "/callback"
REDIRECT_URI = f"http://{HOST}:{PORT}{CALLBACK_PATH}"
SCOPE = "openid profile email offline_access"
LOGIN_TIMEOUT_S = 180
HTTP_TIMEOUT_S = 15


class AuthError(Exception):
    """A safe, user-facing authentication error without request details."""


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def http_json(url, data=None, headers=None):
    body = urllib.parse.urlencode(data).encode() if isinstance(data, dict) else data
    request_headers = {"User-Agent": "Mozilla/5.0 SuperDL-Agora-NativeProbe/0.1", "Accept": "application/json"}
    request_headers.update(headers or {})
    req = urllib.request.Request(url, data=body, headers=request_headers)
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_S) as resp:
            raw = resp.read()
            return resp.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as err:
        try:
            payload = json.loads(err.read())
        except (ValueError, UnicodeError):
            payload = {}
        return err.code, payload


class CallbackServer(http.server.HTTPServer):
    # Windowson a cím-újrahasznosítás két programot is ugyanarra a kapura engedne.
    allow_reuse_address = False
    result = None
    done = None


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):  # never log request lines (they hold the code)
        pass

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path != CALLBACK_PATH:
            self.send_response(404)
            self.end_headers()
            return
        params = urllib.parse.parse_qs(parsed.query)
        values = {k: v[0] for k, v in params.items() if len(v) == 1}
        if not secrets.compare_digest(values.get("state", ""), self.server.expected_state):
            self.send_response(400)
            self.end_headers()
            return
        self.server.result = values
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        szoveg = ("A belépés nem sikerült. Térj vissza a Super Agora ablakába, és próbáld újra."
                  if "error" in values else
                  "Kész. Zárd be ezt a lapot, és térj vissza a Super Agora ablakába.")
        self.wfile.write(("<!DOCTYPE html><html lang='hu'><head><meta charset='utf-8'>"
                          "<title>Super Agora</title></head><body><h1>Super Agora</h1><p>"
                          + szoveg + "</p></body></html>").encode("utf-8"))
        self.server.done.set()


def login(cfg, discovery, cancel=None):
    verifier = b64url(secrets.token_bytes(48))
    challenge = b64url(hashlib.sha256(verifier.encode()).digest())
    state = b64url(secrets.token_bytes(24))
    nonce = b64url(secrets.token_bytes(24))

    try:
        server = CallbackServer((HOST, PORT), Handler)  # loopback only
    except OSError as exc:
        raise AuthError('A bejelentkezési helyi kapcsolódás nem nyitható meg. Ellenőrizd, nincs-e már nyitva másik Super Agora bejelentkezés.') from exc
    server.done = threading.Event()
    server.expected_state = state
    threading.Thread(target=server.serve_forever, daemon=True).start()

    query = urllib.parse.urlencode({
        "response_type": "code",
        "client_id": cfg["client_id"],
        "redirect_uri": REDIRECT_URI,
        "scope": SCOPE,
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "prompt": "select_account",
    })
    try:
        # A failed browser launch must release the callback listener immediately.
        try:
            opened = webbrowser.open(f"{discovery['authorization_endpoint']}?{query}")
        except Exception as exc:
            raise AuthError('Nem sikerült megnyitni a böngészőt. Ellenőrizd az alapértelmezett böngészőt, majd próbáld újra.') from exc
        if not opened:
            raise AuthError('Nem sikerült megnyitni a böngészőt. Ellenőrizd az alapértelmezett böngészőt, majd próbáld újra.')
        if not _wait_callback(server.done, cancel):
            raise AuthError('A bejelentkezés megszakadt vagy lejárt. Próbáld meg újra.')
    finally:
        server.shutdown()
        server.server_close()

    result = server.result or {}
    if "error" in result:
        raise RuntimeError(f"Sign-in failed: {result['error']}")  # no token exchange
    if not secrets.compare_digest(result.get("state", ""), state):
        raise RuntimeError("State mismatch: aborting without token exchange.")
    if "code" not in result:
        raise RuntimeError("No authorization code returned.")

    status, tokens = http_json(discovery["token_endpoint"], {
        "grant_type": "authorization_code",
        "code": result["code"],
        "redirect_uri": REDIRECT_URI,
        "client_id": cfg["client_id"],
        "code_verifier": verifier,  # used once, then discarded
    })
    if status != 200 or "id_token" not in tokens:
        raise RuntimeError(f"Token exchange failed (HTTP {status}).")
    return tokens, nonce


def verify_id_token(cfg, discovery, id_token, nonce=None):
    key = jwt.PyJWKClient(discovery["jwks_uri"], headers={"User-Agent": "Mozilla/5.0 SuperDL-Agora-NativeProbe/0.1"}).get_signing_key_from_jwt(id_token)
    claims = jwt.decode(
        id_token,
        key.key,
        algorithms=["RS256"],
        issuer=cfg["issuer"],
        audience=cfg["client_id"],
        leeway=5,
        options={"require": ["exp", "iss", "aud", "sub"]},
    )
    if nonce is not None and not secrets.compare_digest(claims.get("nonce", ""), nonce):
        raise jwt.InvalidTokenError("nonce mismatch")
    return claims


def call_whoami(cfg, token):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = json.dumps({"path": "nativeProbe:whoami", "args": {}, "format": "json"}).encode()
    status, payload = http_json(cfg["convex_url"].rstrip("/") + "/api/query", body, headers)
    return status, payload


def discover(cfg):
    try:
        status, discovery = http_json(cfg['issuer'] + '/.well-known/openid-configuration')
    except (OSError, TimeoutError) as exc:
        raise AuthError('A bejelentkezési szerver nem érhető el. Ellenőrizd az internetkapcsolatot, majd próbáld újra.') from exc
    if status != 200 or discovery.get('issuer', '').rstrip('/') != cfg['issuer']:
        raise RuntimeError('Invalid discovery')
    return discovery


def renew(cfg, discovery, refresh_token, subject):
    status, tokens = http_json(discovery['token_endpoint'], {
        'grant_type': 'refresh_token', 'refresh_token': refresh_token,
        'client_id': cfg['client_id'],
    })
    if status != 200 or not tokens.get('refresh_token'):
        raise RuntimeError('Refresh failed')
    claims = verify_id_token(cfg, discovery, tokens['id_token'])
    if claims['sub'] != subject:
        raise RuntimeError('Refresh identity changed')
    return tokens, discovery, claims



def _wait_callback(done, cancel):
    import time
    deadline = time.monotonic() + LOGIN_TIMEOUT_S
    while time.monotonic() < deadline:
        if cancel is not None and cancel.is_set():
            return False
        if done.wait(0.1):
            return True
    return False
