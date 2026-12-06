"""OAuth 2.1 endpoints used by MCP clients that cannot send a custom header."""

from __future__ import annotations

import html
import json
import time
from collections import defaultdict
from urllib.parse import parse_qs, urlencode

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from ..config import Settings
from ..oauth import OAuthError, OAuthService, issuer_from
from ..security import hash_api_key

router = APIRouter(tags=["oauth"])

# Very small brute-force guard for the consent password.
_attempts: dict[str, list[float]] = defaultdict(list)
LOCKOUT_WINDOW = 600.0
LOCKOUT_LIMIT = 8


def _service(request: Request) -> OAuthService:
    return request.app.state.oauth


def _settings(request: Request) -> Settings:
    return request.app.state.settings


def _error(error: OAuthError) -> JSONResponse:
    return JSONResponse(
        {"error": error.error, "error_description": error.description},
        status_code=error.status,
    )


def _too_many(ip: str) -> bool:
    now = time.monotonic()
    recent = [stamp for stamp in _attempts[ip] if now - stamp < LOCKOUT_WINDOW]
    _attempts[ip] = recent
    return len(recent) >= LOCKOUT_LIMIT


def _record_failure(ip: str) -> None:
    _attempts[ip].append(time.monotonic())


async def _params(request: Request) -> dict[str, str]:
    """Accept both form-encoded and JSON bodies without extra dependencies."""
    content_type = (request.headers.get("content-type") or "").lower()
    raw = await request.body()
    if "application/json" in content_type:
        try:
            data = json.loads(raw or b"{}")
        except json.JSONDecodeError as exc:
            raise OAuthError("invalid_request", "malformed JSON body") from exc
        return {str(key): str(value) for key, value in (data or {}).items()}
    parsed = parse_qs(raw.decode(errors="ignore"), keep_blank_values=True)
    return {key: values[0] for key, values in parsed.items() if values}


# --- discovery --------------------------------------------------------------


@router.get("/.well-known/oauth-protected-resource")
@router.get("/.well-known/oauth-protected-resource/{path:path}")
def protected_resource(request: Request) -> JSONResponse:
    issuer = issuer_from(request, _settings(request))
    return JSONResponse(OAuthService.protected_resource_metadata(issuer))


@router.get("/.well-known/oauth-authorization-server")
@router.get("/.well-known/oauth-authorization-server/{path:path}")
def authorization_server(request: Request) -> JSONResponse:
    issuer = issuer_from(request, _settings(request))
    return JSONResponse(OAuthService.authorization_server_metadata(issuer))


# --- dynamic client registration -------------------------------------------


@router.post("/oauth/register")
async def register(request: Request) -> JSONResponse:
    try:
        body = await request.json()
        if not isinstance(body, dict):
            raise OAuthError("invalid_client_metadata", "body must be an object")
        return JSONResponse(_service(request).register_client(body), status_code=201)
    except json.JSONDecodeError:
        return _error(OAuthError("invalid_client_metadata", "malformed JSON body"))
    except OAuthError as exc:
        return _error(exc)


# --- consent ----------------------------------------------------------------


def _consent_page(
    client_name: str,
    client_id: str,
    redirect_uri: str,
    scope: str,
    state: str,
    challenge: str,
    error: str | None = None,
) -> HTMLResponse:
    scopes = {
        "read": "读取健康数据（步数、心率、睡眠、血氧、压力、运动、身体）",
        "sync": "触发同步任务",
    }
    scope_rows = "".join(
        f"<li><strong>{html.escape(name)}</strong> — {html.escape(desc)}</li>"
        for name, desc in scopes.items()
        if name in scope.split()
    )
    hidden = "".join(
        f'<input type="hidden" name="{key}" value="{html.escape(value)}" />'
        for key, value in (
            ("client_id", client_id),
            ("redirect_uri", redirect_uri),
            ("scope", scope),
            ("state", state),
            ("code_challenge", challenge),
        )
    )
    warning = (
        f'<p class="err">{html.escape(error)}</p>' if error else ""
    )
    return HTMLResponse(
        f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>授权 Mi Health Pro</title>
<style>
  :root {{ color-scheme: light dark; }}
  body {{ margin:0; min-height:100vh; display:flex; align-items:center;
         justify-content:center; background:#f2f2f7; color:#101014;
         font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC",sans-serif; }}
  @media (prefers-color-scheme: dark) {{
    body {{ background:#000; color:#f5f5f7; }}
    .card {{ background:#1c1c1e !important; border-color:rgba(84,84,88,.44) !important; }}
    input {{ background:#2c2c2e; color:#f5f5f7; border-color:rgba(84,84,88,.6); }}
    .muted {{ color:#a1a1a8 !important; }}
  }}
  .card {{ width:min(440px,92vw); background:#fff; border:1px solid rgba(60,60,67,.12);
          border-radius:20px; padding:28px; box-shadow:0 8px 30px -18px rgba(0,0,0,.25); }}
  h1 {{ font-size:20px; margin:0 0 6px; letter-spacing:-.02em; }}
  .muted {{ color:#6e6e76; font-size:13px; }}
  ul {{ padding-left:18px; font-size:13px; line-height:1.8; }}
  input[type=password] {{ width:100%; box-sizing:border-box; padding:10px 12px; margin-top:14px;
          border:1px solid rgba(60,60,67,.18); border-radius:12px; font-size:14px; background:#fff; }}
  button {{ margin-top:16px; width:100%; padding:11px; border:0; border-radius:999px;
          background:#007aff; color:#fff; font-size:15px; font-weight:600; cursor:pointer; }}
  .err {{ color:#ff3b30; font-size:13px; margin:10px 0 0; }}
  .foot {{ margin-top:16px; font-size:11px; color:#9a9aa2; line-height:1.6; }}
</style></head>
<body><form class="card" method="post" action="/oauth/authorize">
  <h1>授权访问 Mi Health Pro</h1>
  <p class="muted">客户端 <strong>{html.escape(client_name)}</strong> 请求访问你的健康数据。</p>
  <ul>{scope_rows}</ul>
  {hidden}
  <input type="password" name="password" placeholder="管理密码" autofocus autocomplete="current-password" />
  {warning}
  <button type="submit">允许访问</button>
  <p class="foot">只有你能在服务端配置的管理密码可以批准此请求。授权后客户端会获得一枚 1 小时后过期的访问令牌。</p>
</form></body></html>"""
    )


@router.get("/oauth/authorize")
def authorize_form(request: Request) -> HTMLResponse:
    params = request.query_params
    service = _service(request)
    client_id = params.get("client_id", "")
    redirect_uri = params.get("redirect_uri", "")
    scope = params.get("scope", "read")
    state = params.get("state", "")
    challenge = params.get("code_challenge", "")

    client = service.get_client(client_id)
    if client is None:
        return HTMLResponse("<h1>未知的客户端</h1>", status_code=400)
    allowed = json.loads(client["redirect_uris"])
    if redirect_uri not in allowed:
        return HTMLResponse("<h1>redirect_uri 与注册信息不符</h1>", status_code=400)
    if params.get("code_challenge_method", "S256") != "S256" or not challenge:
        return HTMLResponse("<h1>仅支持 PKCE (S256)</h1>", status_code=400)

    return _consent_page(
        client_name=str(client["client_name"] or client_id),
        client_id=client_id,
        redirect_uri=redirect_uri,
        scope=scope,
        state=state,
        challenge=challenge,
    )


@router.post("/oauth/authorize")
async def authorize_submit(request: Request):
    service = _service(request)
    ip = request.client.host if request.client else "unknown"

    try:
        form = await _params(request)
    except OAuthError:
        return HTMLResponse("<h1>请求格式错误</h1>", status_code=400)

    client_id = form.get("client_id", "")
    redirect_uri = form.get("redirect_uri", "")
    scope = form.get("scope", "read")
    state = form.get("state", "")
    challenge = form.get("code_challenge", "")
    password = form.get("password", "")

    client = service.get_client(client_id)
    if client is None:
        return HTMLResponse("<h1>未知的客户端</h1>", status_code=400)
    allowed = json.loads(client["redirect_uris"])
    if redirect_uri not in allowed:
        return HTMLResponse("<h1>redirect_uri 与注册信息不符</h1>", status_code=400)

    if _too_many(ip):
        return _consent_page(
            str(client["client_name"] or client_id), client_id, redirect_uri, scope, state,
            challenge, "尝试次数过多，请稍后再试",
        )

    expected = request.app.state.admin_password
    if not expected:
        return HTMLResponse(
            "<h1>未配置管理密码</h1><p>请在 .env 中设置 MIHP_ADMIN_PASSWORD 后重启。</p>",
            status_code=503,
        )
    if not password or password != expected:
        _record_failure(ip)
        return _consent_page(
            str(client["client_name"] or client_id), client_id, redirect_uri, scope, state,
            challenge, "密码不正确",
        )

    try:
        code = service.create_code(client_id, redirect_uri, scope, challenge)
    except OAuthError as exc:
        return _consent_page(
            str(client["client_name"] or client_id), client_id, redirect_uri, scope, state,
            challenge, exc.description,
        )

    query = {"code": code}
    if state:
        query["state"] = state
    return RedirectResponse(f"{redirect_uri}?{urlencode(query)}", status_code=302)


# --- token ------------------------------------------------------------------


@router.post("/oauth/token")
async def token(request: Request) -> JSONResponse:
    service = _service(request)
    try:
        form = await _params(request)
    except OAuthError as exc:
        return _error(exc)

    grant = form.get("grant_type", "")
    client_id = form.get("client_id", "")
    secret = form.get("client_secret") or None
    try:
        if grant == "authorization_code":
            pair = service.exchange_code(
                code=form.get("code", ""),
                client_id=client_id,
                redirect_uri=form.get("redirect_uri", ""),
                verifier=form.get("code_verifier", ""),
                client_secret=secret,
            )
        elif grant == "refresh_token":
            pair = service.refresh(form.get("refresh_token", ""), client_id, secret)
        else:
            raise OAuthError("unsupported_grant_type", f"unsupported grant_type: {grant}")
    except OAuthError as exc:
        return _error(exc)

    return JSONResponse(
        {
            "access_token": pair.access_token,
            "token_type": "Bearer",
            "expires_in": pair.expires_in,
            "refresh_token": pair.refresh_token,
            "scope": pair.scope,
        },
        headers={"Cache-Control": "no-store"},
    )


def bearer_scopes(request: Request, token: str) -> frozenset[str] | None:
    """Shared by REST deps and the MCP middleware."""
    verified = request.app.state.oauth.verify_access_token(token)
    return verified["scopes"] if verified else None


__all__ = ["router", "bearer_scopes", "hash_api_key"]
