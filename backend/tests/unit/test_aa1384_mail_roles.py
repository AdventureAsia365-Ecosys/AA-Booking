"""AA-1384 (S308; business owner decision D16) — role mailboxes of Booking system e-mail, read from the CIS setting
through ``catalog.v_mail_role_mailboxes_v1`` (CIS 530): the reader, Reply-To per mail role, the prod-only blind copy,
the SES request, and each mail kind end to end (agency invoice reminder -> sales@, supplier request / withdrawn notice /
purchase order -> info@, contract expiry staff e-mail -> admin@). Invented values only."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from app import mail_roles, mailer
from app.agency_billing import reminders
from app.b2b import supplier_request_mail as srm
from app.finance import supplier_orders as orders
from app.settings import Settings
from app.supply import contract_expiry_mail
from app.supply.contract_expiry_mail import Mailer
from tests.unit import test_aa1037_g_extras as g_extras
from tests.unit import test_aa1074_finance as finance
from tests.unit import test_aa1177_contract_expiry_mail as expiry
from tests.unit import test_aa1357_supplier_requests as requests_tests
from tests.unit.fakes import ScriptedConn

VALUE = {"technical": "admin@adventure.asia", "agency": "sales@adventure.asia", "supplier": "info@adventure.asia",
         "copy_roles": ["agency", "supplier"]}  # fmt: skip
FRAGMENT = "FROM catalog.v_mail_role_mailboxes_v1"


def with_roles(conn: ScriptedConn, value: Any = None, version: int = 0) -> ScriptedConn:
    return conn.on(FRAGMENT, {"mailboxes": VALUE if value is None else value, "version": version})


def _msg(to: str = "someone@example.test") -> mailer.Message:
    return mailer.Message(to=to, subject="S", text="T", html="H")


class FakeSesClient:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def send_email(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        return {"MessageId": "m-1"}


# ── reader ───────────────────────────────────────────────────────────────────────────────────────────────────────


def test_the_view_select_names_its_columns() -> None:
    assert mail_roles.ROLES_SQL == "SELECT mailboxes, version FROM catalog.v_mail_role_mailboxes_v1"


@pytest.mark.asyncio
async def test_load_reads_the_view() -> None:
    boxes = await mail_roles.load(with_roles(ScriptedConn(), version=3))
    assert boxes is not None and boxes.version == 3
    assert boxes.addresses == {"technical": "admin@adventure.asia", "agency": "sales@adventure.asia",
                               "supplier": "info@adventure.asia"}  # fmt: skip
    assert boxes.copy_roles == {"agency", "supplier"}


@pytest.mark.asyncio
async def test_load_accepts_jsonb_as_text() -> None:
    import json

    boxes = await mail_roles.load(ScriptedConn().on(FRAGMENT, {"mailboxes": json.dumps(VALUE), "version": 1}))
    assert boxes is not None and boxes.addresses["supplier"] == "info@adventure.asia"


@pytest.mark.asyncio
async def test_load_is_none_when_the_view_is_missing_or_empty() -> None:
    assert await mail_roles.load(ScriptedConn()) is None  # no row
    broken = ScriptedConn().on(FRAGMENT, OSError("down"))
    assert await mail_roles.load(broken) is None
    assert await mail_roles.load(ScriptedConn().on(FRAGMENT, {"mailboxes": ["x"], "version": 1})) is None


def test_a_bad_address_leaves_only_that_role_out() -> None:
    boxes = mail_roles.parse({**VALUE, "agency": "Sales <sales@adventure.asia>", "copy_roles": ["agency", "nope"]})
    assert boxes is not None and "agency" not in boxes.addresses and boxes.copy_roles == {"agency"}
    assert mail_roles.parse({**VALUE, "technical": "a@x.test\r\nBcc: b@x.test"}).addresses.get("technical") is None  # type: ignore[union-attr]
    assert mail_roles.parse({**VALUE, "copy_roles": "agency"}).copy_roles == frozenset()  # type: ignore[union-attr]


# ── routing ──────────────────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("role", "address"),
    [("technical", "admin@adventure.asia"), ("agency", "sales@adventure.asia"), ("supplier", "info@adventure.asia")],
)
def test_reply_to_per_role_and_no_copy_outside_prod(role: str, address: str) -> None:
    out = mail_roles.route(_msg(), role, mail_roles.parse(VALUE), environment="dev")
    assert out.reply_to == (address,) and out.bcc == ()


def test_prod_copies_the_copy_roles_only_and_never_the_role_mailbox_itself() -> None:
    boxes = mail_roles.parse(VALUE)
    assert mail_roles.route(_msg(), "agency", boxes, environment="prod").bcc == ("sales@adventure.asia",)
    assert mail_roles.route(_msg(), "supplier", boxes, environment="prod").bcc == ("info@adventure.asia",)
    assert mail_roles.route(_msg(), "technical", boxes, environment="prod").bcc == ()
    assert mail_roles.route(_msg("INFO@adventure.asia"), "supplier", boxes, environment="prod").bcc == ()


def test_unknown_mailboxes_leave_the_message_as_it_was() -> None:
    assert mail_roles.route(_msg(), "supplier", None, environment="prod") == _msg()
    with pytest.raises(ValueError):
        mail_roles.route(_msg(), "sales", None, environment="prod")


def test_every_mail_kind_has_a_role() -> None:
    assert mail_roles.KIND_ROLES == {
        "bk_agency_invoice_reminders": "agency",
        "bk_supplier_request_mail": "supplier",
        "bk_supplier_order_send": "supplier",
        "bk_contract_expiry_watch": "technical",
        "bk_price_version_expiry_watch": "technical",  # AA-1446
    }


@pytest.mark.asyncio
async def test_send_sets_reply_to_and_bcc_and_keeps_the_from() -> None:
    client = FakeSesClient()
    message = mailer.Message("a@example.test", "S", "T", "H", reply_to=("info@adventure.asia",),
                             bcc=("info@adventure.asia",))  # fmt: skip
    await mailer.send(client, message, sender="noreply@x.test")
    kw = client.calls[0]
    assert kw["FromEmailAddress"] == "noreply@x.test"
    assert kw["ReplyToAddresses"] == ["info@adventure.asia"]
    assert kw["Destination"] == {"ToAddresses": ["a@example.test"], "BccAddresses": ["info@adventure.asia"]}
    plain = FakeSesClient()
    await mailer.send(plain, _msg(), sender="noreply@x.test")
    assert "ReplyToAddresses" not in plain.calls[0] and plain.calls[0]["Destination"] == {
        "ToAddresses": ["someone@example.test"]
    }


# ── each mail kind ───────────────────────────────────────────────────────────────────────────────────────────────


class Capture:
    def __init__(self) -> None:
        self.sent: list[mailer.Message] = []

    async def __call__(self, message: mailer.Message) -> str:
        self.sent.append(message)
        return f"m-{len(self.sent)}"


@pytest.mark.asyncio
async def test_a_supplier_request_on_dev_replies_to_info_without_a_copy() -> None:
    send = Capture()
    await srm.run_mail(with_roles(requests_tests._mail_conn()), requests_tests.SETTINGS, send, requests_tests.REQ, 0)
    (message,) = send.sent
    assert message.to == "staff@x.test" and message.reply_to == ("info@adventure.asia",) and message.bcc == ()


@pytest.mark.asyncio
async def test_a_supplier_request_in_prod_replies_to_info_with_a_copy() -> None:
    send = Capture()
    prod = Settings(database_url="postgresql://u@h/db", environment="prod", ses_from_address="noreply@x.test")
    await srm.run_mail(with_roles(requests_tests._mail_conn()), prod, send, requests_tests.REQ, 1)
    (message,) = send.sent
    assert message.to == "sales@rr.test"
    assert message.reply_to == ("info@adventure.asia",) and message.bcc == ("info@adventure.asia",)


@pytest.mark.asyncio
async def test_the_withdrawn_notice_replies_to_info() -> None:
    send = Capture()
    out = await srm.run_withdrawn(
        with_roles(requests_tests._mail_conn("cancelled")), requests_tests.SETTINGS, send, requests_tests.REQ
    )
    assert out["outcome"] == "sent" and send.sent[0].reply_to == ("info@adventure.asia",)


@pytest.mark.asyncio
async def test_a_supplier_request_still_goes_out_when_the_view_cannot_be_read() -> None:
    send = Capture()
    conn = requests_tests._mail_conn().on(FRAGMENT, OSError("down"))
    out = await srm.run_mail(conn, requests_tests.SETTINGS, send, requests_tests.REQ, 0)
    assert out["outcome"] == "sent" and send.sent[0].reply_to == ()


@pytest.mark.asyncio
async def test_a_purchase_order_replies_to_info() -> None:
    send = Capture()
    conn = with_roles(finance.order_conn(finance.SENDING))
    conn.on("WHERE b.supplier_order_id = $1::uuid AND b.status = 'pending'", [])
    out = await orders.run_send(conn, finance._settings(environment="prod"), send, finance.ORDER)  # type: ignore[arg-type]
    assert out["outcome"] == "sent"
    (message,) = send.sent
    assert message.reply_to == ("info@adventure.asia",) and message.bcc == ("info@adventure.asia",)


@pytest.mark.asyncio
async def test_an_agency_invoice_reminder_replies_to_sales() -> None:
    send = Capture()
    conn = with_roles(g_extras.reminder_conn([g_extras.overdue_row()]))
    await reminders.run(conn, g_extras.mail_settings(environment="dev"), send, today=date(2026, 11, 5), actor="j")
    (message,) = send.sent
    assert message.reply_to == ("sales@adventure.asia",) and message.bcc == ()
    prod = Capture()
    conn = with_roles(g_extras.reminder_conn([g_extras.overdue_row()]))
    await reminders.run(conn, g_extras.mail_settings(), prod, today=date(2026, 11, 5), actor="j")
    assert prod.sent[0].bcc == ("sales@adventure.asia",)


@pytest.mark.asyncio
async def test_the_contract_expiry_staff_mail_replies_to_admin_without_a_copy() -> None:
    ses = expiry.FakeSes()
    mail = Mailer(ses, "prod", "https://booking.example.test")
    await contract_expiry_mail.run(
        with_roles(expiry._conn([expiry._row()])),  # type: ignore[arg-type]
        mail,
        today=expiry.TODAY,
        window_days=60,
    )
    assert ses.sent and all(m.reply_to == ("admin@adventure.asia",) and m.bcc == () for m in ses.sent)
