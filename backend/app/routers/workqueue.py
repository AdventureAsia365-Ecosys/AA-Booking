"""``GET /booking/workqueue/v1/counts`` — what waits in Booking for a staff member, for another app's Today (AA-1389,
root ADR 0025 decision 6, contract ``workqueue.counts.v1``; route class ``workqueue``, ADR 0006 §8 rule 6 as amended).

Steps, in order:

1. a query string -> 400 ``no_params`` (GET only: any other method is 405);
2. the serve switch off -> 503 ``workqueue_disabled`` (:class:`app.workqueue.Limits`: the bk-092 settings row, off when
   unreadable, and off outside dev / test / local until root ADR 0025 Phase B);
3. no Bearer -> 401 ``missing_bearer_token``; a view-as header (any ``*-view-as``) -> 403 ``view_as_refused``;
4. the token, on the route's OWN verifier (WORKFORCE x {cis-admin, crm-staff},
   :func:`app.auth.identity_config.build_workqueue_verifier`; never the staff verifier): 401 ``invalid_token`` unless
   it verifies; a verified token of another client of the pool (``booking-staff``, ``breakglass``, ``academy-web``, a
   preview client) or a token of another Cognito pool -> 403 ``wrong_audience``; the self-service scope
   ``aws.cognito.signin.user.admin`` -> 403 ``scope_refused``; no key set or no verifier -> 503 ``auth_unavailable``;
5. per person ``(iss, sub)`` and per peer client and minute -> 429 ``rate_limited`` with Retry-After (both windows
   checked before either is counted);
6. the person, read only (:func:`app.workqueue.resolve_serve`), then the counts (:func:`app.workqueue.count_queues`).

No outbound HTTP (T2); identity from the token only, ``x-admin-*`` and forwarding headers ignored (T3);
``Cache-Control: no-store``; no CORS header. Log lines ``workqueue_counts_served`` / ``workqueue_counts_refused``:
client kind, ``sub``, access, number of queues, reason, ms; never a token, e-mail, name or count value.
"""

from __future__ import annotations

import logging
import time

import jwt
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app import workqueue as wq
from app.auth import identity_config
from app.auth.identity_verifier import AuthUnavailable, InvalidToken

log = logging.getLogger(__name__)

router = APIRouter(prefix="/booking/workqueue/v1", tags=["workqueue"])

NO_STORE = {"Cache-Control": "no-store"}
SELF_SERVICE_SCOPE = "aws.cognito.signin.user.admin"
CLIENT_NOT_ALLOWED = "client not allowed"


def _refuse(status: int, reason: str, client: str = "-", headers: dict[str, str] | None = None) -> JSONResponse:
    log.warning("workqueue_counts_refused app=%s status=%s reason=%s client=%s", wq.APP, status, reason, client)
    extra = {"WWW-Authenticate": "Bearer"} if status == 401 else {}
    return JSONResponse({"detail": reason}, status_code=status, headers={**NO_STORE, **extra, **(headers or {})})


def _bearer(request: Request) -> str | None:
    value = request.headers.get("authorization") or ""
    if value[:7].lower() != "bearer " or not value[7:].strip():
        return None
    return value[7:].strip()


def _claims(token: str) -> dict:
    """The payload WITHOUT any check: only to word a refusal or read the scope of a token already verified."""
    try:
        claims = jwt.decode(token, options={"verify_signature": False})
    except jwt.PyJWTError:
        return {}
    return claims if isinstance(claims, dict) else {}


def _foreign_pool(token: str, workforce_issuer: str) -> bool:
    iss = _claims(token).get("iss")
    return isinstance(iss, str) and iss.startswith("https://cognito-idp.") and iss != workforce_issuer


def self_service_scope(token: str) -> bool:
    scope = _claims(token).get("scope")
    if scope is None:
        return False
    return not isinstance(scope, str) or SELF_SERVICE_SCOPE in scope.split()


async def _verify(request: Request, token: str) -> tuple[object | None, JSONResponse | None]:
    """(principal, None) or (None, refusal)."""
    settings = request.app.state.settings
    verifier = getattr(request.app.state, "workqueue_verifier", None)
    if verifier is None:
        return None, _refuse(503, "auth_unavailable")
    try:
        return await verifier.verify(token), None
    except InvalidToken as exc:
        if str(exc) == CLIENT_NOT_ALLOWED or (
            str(exc) == "unknown issuer" and _foreign_pool(token, settings.cognito_workforce_issuer)
        ):
            return None, _refuse(403, "wrong_audience")
        return None, _refuse(401, "invalid_token")
    except AuthUnavailable:
        return None, _refuse(503, "auth_unavailable")


async def _pool_or_none(request: Request) -> object | None:
    """The pool for the settings row, or None (no database: the switch reads as off)."""
    db = request.app.state.db
    if not db.configured:
        return None
    try:
        return await db.pool()
    except Exception as exc:  # noqa: BLE001 — the switch then reads as off (503 workqueue_disabled), never a 500
        log.warning("workqueue_counts_pool_unavailable error=%s", type(exc).__name__)
        return None


@router.get(
    "/counts",
    response_model=wq.WorkqueueCounts,
    summary="Booking open-item counts of a staff member of another app (counts only)",
)
async def workqueue_counts(request: Request) -> JSONResponse:
    started = time.monotonic()
    if request.url.query:
        return _refuse(400, "no_params")
    settings = request.app.state.settings
    limits = await wq.Limits.current(settings.environment, await _pool_or_none(request))
    if not limits.serve_enabled:
        return _refuse(503, "workqueue_disabled")
    token = _bearer(request)
    if token is None:
        return _refuse(401, "missing_bearer_token")
    if any(name.lower().endswith("-view-as") for name in request.headers.keys()):
        return _refuse(403, "view_as_refused")
    principal, refusal = await _verify(request, token)
    if refusal is not None:
        return refusal
    client = identity_config.workqueue_clients(settings).get(principal.client_id, "unknown")
    if self_service_scope(token):
        return _refuse(403, "scope_refused", client)
    retry = wq.rate_limited(principal.iss, principal.sub, principal.client_id, limits)
    if retry is not None:
        return _refuse(429, "rate_limited", client, {"Retry-After": str(retry)})
    return await _serve(request, principal, token, client, started)


async def _serve(request: Request, principal, token: str, client: str, started: float) -> JSONResponse:
    db = request.app.state.db
    if not db.configured:
        return _refuse(503, "unavailable", client)
    try:
        pool = await db.pool()
        resolved = await wq.resolve_serve(pool, principal, token, request.url.path)
        queues = await wq.count_queues(pool, resolved.staff) if resolved.staff is not None else []
    except Exception as exc:  # noqa: BLE001 — never a 500 body or a 0: the relay shows "unavailable"
        log.error("workqueue_counts_unavailable app=%s error=%s", wq.APP, type(exc).__name__)
        return _refuse(503, "unavailable", client)
    log.info(
        "workqueue_counts_served app=%s client=%s sub=%s access=%s queues=%s reason=%s ms=%s",
        wq.APP,
        client,
        principal.sub,
        resolved.access,
        len(queues),
        resolved.reason,
        int((time.monotonic() - started) * 1000),
    )
    return JSONResponse(wq.body(resolved.access, queues), headers=NO_STORE)
