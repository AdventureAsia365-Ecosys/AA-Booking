"""Booking staff-surface issuers for the multi-issuer verifier (root ADR 0006 §8, ADR 0006a; AA-680 Phase 2).

Booking staff routes accept exactly:

- **WORKFORCE** (Cognito staff pool) x {booking-staff, breakglass}: access tokens only
  (``token_use == "access"``), audience = the ``client_id`` claim (Cognito access tokens carry no ``aud``), roles from
  ``cognito:groups``. The Preview-only ``booking-staff-preview`` client (AA-911 decision D-1, root ADR 0006a A11) went
  with the Vercel Preview host ``booking-preview.`` (AA-911 Vercel retirement, S272, root ADR 0006a A13): its default
  id is empty, so a token of the deleted client is 401. A client set through ``COGNITO_BOOKING_STAFF_PREVIEW_CLIENT_ID``
  is still capped at read-only by ``app.auth.staff`` (:func:`is_preview_client`), never accepted uncapped.
  ``cis-admin`` is deliberately left out until a CIS screen really calls the Booking API (least privilege; ADR 0006
  §8 rule 6 lists it, the AA-680 notes record the deviation).
- **BRIDGE** (the CIS-minted Booking token, ADR 0004 O1 / CIS PR #721) during the transition only (ADR 0006a A6):
  ``aud = booking``, no ``token_use``, the role in ``cis_role``. AA-680 PR-4 deletes it: set :data:`BRIDGE_ENABLED`
  to False (or drop the entry), then the CIS mint, JWKS route and signing secret.

The Dev values are code constants with optional env overrides read by ``app.settings``
(``COGNITO_WORKFORCE_ISSUER``, ``COGNITO_BOOKING_STAFF_CLIENT_ID``, ``COGNITO_BREAKGLASS_CLIENT_ID``,
``COGNITO_BOOKING_STAFF_PREVIEW_CLIENT_ID``, same names as CIS
``api/core/identity_config.py``), so the ECS task definition needs no new variable. Client ids are public values
(they appear in every authorize URL); client secrets never live here. The issuer is the pool issuer (``identity.tf``
outputs and the pool's ``/.well-known/openid-configuration``), never the custom sign-in domain.

The verifier (``app.auth.identity_verifier``) is a byte copy of AA-CIS-App ``api/core/identity_verifier.py``: never edit
it here. One JWKS cache per issuer; the lifespan prefetches both key sets in the background (the JWKS is reached
through the single NAT instance) and logs ``identity_jwks_prefetched`` per issuer.
"""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from app.auth.identity_verifier import IssuerConfig, JwksFetcher, MultiIssuerVerifier

if TYPE_CHECKING:
    from app.settings import Settings

log = logging.getLogger(__name__)

# Public by design (every token and the JWKS URL carry it); the AA-902 resource-ID check skips this line.
DEV_WORKFORCE_ISSUER = "https://cognito-idp.us-west-1.amazonaws.com/us-west-1_bCcFvbSOS"  # docs-lint: ignore
DEV_BOOKING_STAFF_CLIENT_ID = "5ifl9dgkr8a5outnmsjc8v1kt3"
DEV_BREAKGLASS_CLIENT_ID = "2g3f3ncfuqdiuu1o5b70o4h0lq"
# AA-911 D-1: the Preview-only booking-staff-preview client. Empty since the Vercel retirement (S272): AA-CIS-Infra
# deletes the client with the booking-preview. host. Empty = no preview client accepted (fail closed).
DEV_BOOKING_STAFF_PREVIEW_CLIENT_ID = ""
# AA-1389 (root ADR 0025 decision 6): the CRM staff console client, accepted only by GET /booking/workqueue/v1/counts.
DEV_CRM_STAFF_CLIENT_ID = "7hhpl5q23ccm5pfjd55klo9l11"

# IssuerConfig.name of each accepted issuer; app.auth.staff picks the identity rules by it.
WORKFORCE = "workforce"
BRIDGE = "bridge"

# AA-911 (S271, root ADR 0019 d23): the bridge is OFF. The staff admin runs on its own host with the WORKFORCE
# booking-staff client, and CIS no longer mints bridge tokens (/auth/booking-token is gone). Production accepts the
# WORKFORCE issuer only; a bridge token is 401. The bridge code paths below are kept only for the test issuer of
# tests/staff_tokens.py (include_bridge=True) until the endpoint tests move to WORKFORCE tokens, then deleted.
BRIDGE_ENABLED = False
BRIDGE_AUDIENCE = "booking"


def preview_client_ids(settings: Settings) -> frozenset[str]:
    """The Preview-only client ids (AA-911 D-1): accepted, but every session from them is capped at read-only."""
    preview = settings.cognito_booking_staff_preview_client_id
    return frozenset({preview}) if preview else frozenset()


def is_preview_client(settings: Settings, client_id: str | None) -> bool:
    return bool(client_id) and client_id in preview_client_ids(settings)


def workforce_config(settings: Settings) -> IssuerConfig:
    """WORKFORCE x {booking-staff, breakglass, booking-staff-preview when configured}, Cognito access-token profile."""
    return IssuerConfig(
        issuer=settings.cognito_workforce_issuer,
        client_ids=frozenset({settings.cognito_booking_staff_client_id, settings.cognito_breakglass_client_id})
        | preview_client_ids(settings),
        name=WORKFORCE,
    )


def bridge_config(settings: Settings) -> IssuerConfig:
    """The CIS bridge token: RS256 against the CIS JWKS, ``aud = booking``, role in ``cis_role``."""
    return IssuerConfig(
        issuer=settings.staff_jwt_issuer,
        client_ids=frozenset({BRIDGE_AUDIENCE}),
        jwks_url=settings.cis_jwks_url,
        audience_claim="aud",
        token_use=None,
        groups_claim="cis_role",
        name=BRIDGE,
    )


def booking_staff_issuers(settings: Settings, *, include_bridge: bool | None = None) -> tuple[IssuerConfig, ...]:
    """The accepted staff issuers. ``include_bridge`` None = :data:`BRIDGE_ENABLED` (production: off)."""
    issuers = [workforce_config(settings)]
    if BRIDGE_ENABLED if include_bridge is None else include_bridge:
        issuers.append(bridge_config(settings))
    return tuple(issuers)


def build_staff_verifier(
    settings: Settings, fetcher: JwksFetcher | None = None, *, include_bridge: bool | None = None
) -> MultiIssuerVerifier:
    return MultiIssuerVerifier(booking_staff_issuers(settings, include_bridge=include_bridge), fetcher)


def build_ops_reader_verifier(settings: Settings, fetcher: JwksFetcher | None = None) -> MultiIssuerVerifier | None:
    """AA-1171: WORKFORCE x {cis-admin}, for GET /booking/ops/checks only (the CIS alerts catalogue relays the staff
    member's own CIS admin token). None while COGNITO_CIS_ADMIN_CLIENT_ID is unset."""
    if not settings.cognito_cis_admin_client_id:
        return None
    cfg = IssuerConfig(
        issuer=settings.cognito_workforce_issuer,
        client_ids=frozenset({settings.cognito_cis_admin_client_id}),
        name=WORKFORCE,
    )
    return MultiIssuerVerifier((cfg,), fetcher)


# AA-1389: IssuerConfig.name of the workqueue serve route's own verifier.
WORKQUEUE = "workqueue"


def workqueue_clients(settings: Settings) -> dict[str, str]:
    """client id -> client kind accepted by GET /booking/workqueue/v1/counts: cis-admin (when configured) and crm-staff,
    never a Booking client (booking-staff, breakglass, the preview client; the settings check refuses an overlap)."""
    clients = {settings.cognito_cis_admin_client_id: "cis-admin", settings.cognito_crm_staff_client_id: "crm-staff"}
    return {cid: kind for cid, kind in clients.items() if cid}


def build_workqueue_verifier(settings: Settings, fetcher: JwksFetcher | None = None) -> MultiIssuerVerifier | None:
    """AA-1389 (root ADR 0025 6.3): WORKFORCE x {cis-admin, crm-staff}, its own verifier (the peer clients are never in
    the staff issuers). None when neither client is configured (the route then answers 503)."""
    clients = workqueue_clients(settings)
    if not clients:
        return None
    cfg = IssuerConfig(issuer=settings.cognito_workforce_issuer, client_ids=frozenset(clients), name=WORKQUEUE)
    return MultiIssuerVerifier((cfg,), fetcher)


def issuer_kind(verifier: MultiIssuerVerifier, iss: str) -> str | None:
    """:data:`WORKFORCE`, :data:`BRIDGE` (the IssuerConfig name of ``iss``) or None for an issuer it does not hold."""
    for cfg in verifier.issuers:
        if cfg.issuer == iss:
            return cfg.name or None
    return None


async def prefetch_staff_jwks(verifier: MultiIssuerVerifier) -> dict[str, int]:
    """Load every issuer's key set once. Never raises: a failure is logged and the verifier retries on first use."""
    try:
        counts = await verifier.prefetch()
    except Exception as exc:  # noqa: BLE001 — start-up must never fail on the identity prefetch
        log.warning("identity_jwks_prefetch_failed error=%s", type(exc).__name__)
        return {}
    for iss, count in counts.items():
        if count:
            log.info("identity_jwks_prefetched issuer=%s keys=%s", iss, count)
        else:
            log.warning("identity_jwks_prefetch_empty issuer=%s", iss)
    return counts


def start_staff_jwks_prefetch(verifier: MultiIssuerVerifier, settings: Settings) -> asyncio.Task[dict[str, int]] | None:
    """Lifespan hook: :func:`prefetch_staff_jwks` in the background, so a slow JWKS fetch through the NAT never delays
    start-up. None (nothing started) when ``ENVIRONMENT == "test"``, so TestClient runs make no network call."""
    if settings.environment == "test":
        return None
    return asyncio.create_task(prefetch_staff_jwks(verifier), name="booking-identity-jwks-prefetch")


async def stop_staff_jwks_prefetch(task: asyncio.Task[dict[str, int]] | None) -> None:
    """Cancel the prefetch if it is still running at shutdown; swallows whatever it raised."""
    if task is None:
        return
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
