"""The operator's guides of the supplier request timings (AA-1357, bk-081;
:mod:`app.pricing.policy_params_supplier_requests`), in the shape of :mod:`app.pricing.policy_guides` (split out
of it: file size limit). Text only."""

from __future__ import annotations

PARTS = ("what", "raise", "lower", "when", "example")


def _g(en: tuple[str, str, str, str, str], vi: tuple[str, str, str, str, str]) -> dict[str, dict[str, str]]:
    return {"en": dict(zip(PARTS, en, strict=True)), "vi": dict(zip(PARTS, vi, strict=True))}


SUPPLIER_REQUEST_GUIDES: dict[str, dict[str, dict[str, str]]] = {
    "supplier_request_answer_hours": _g(
        (
            "How many hours a supplier has to answer a booking request AA sends before the agency quotes its client; "
            "after that the request shows as overdue to the staff and the agency sees the due time pass.",
            "Suppliers get more time; the agency waits longer before it knows whether the trip can run.",
            "Agencies get answers sooner, but slow suppliers go overdue more often and staff chase more.",
            "Raise it in peak season or for suppliers that answer slowly; lower it when agencies lose clients "
            "while they wait.",
            "Starting value 24 hours.",
        ),
        (
            "Nhà cung cấp có bao nhiêu giờ để trả lời yêu cầu đặt chỗ AA gửi trước khi đại lý báo giá cho khách; quá "
            "thời hạn yêu cầu hiện là quá hạn với nhân viên và đại lý thấy hạn trả lời đã qua.",
            "Nhà cung cấp có thêm thời gian; đại lý chờ lâu hơn mới biết chuyến có chạy được không.",
            "Đại lý nhận trả lời sớm hơn, nhưng nhà cung cấp chậm hay bị quá hạn hơn và nhân viên phải đôn đốc "
            "nhiều hơn.",
            "Tăng vào mùa cao điểm hoặc với nhà cung cấp trả lời chậm; giảm khi đại lý mất khách vì phải chờ.",
            "Giá trị ban đầu 24 giờ.",
        ),
    ),
    "supplier_request_first_reminder_hours": _g(
        (
            "How many hours after a booking request is sent the supplier gets the first reminder e-mail and the staff "
            "a notification, when the supplier has not answered yet.",
            "Fewer reminders reach suppliers that answer within the day; a silent supplier is chased later.",
            "Silent suppliers are chased sooner, but suppliers that were about to answer get a reminder too.",
            "Keep it below the hours to answer so the supplier is reminded before the request is overdue.",
            "Starting value 12 hours (half of the 24 hours to answer).",
        ),
        (
            "Bao nhiêu giờ sau khi gửi yêu cầu đặt chỗ thì nhà cung cấp nhận e-mail nhắc đầu tiên và nhân viên nhận "
            "thông báo, khi nhà cung cấp chưa trả lời.",
            "Ít nhắc hơn với nhà cung cấp trả lời trong ngày; nhà cung cấp im lặng bị đôn đốc muộn hơn.",
            "Nhà cung cấp im lặng bị đôn đốc sớm hơn, nhưng nhà cung cấp sắp trả lời cũng nhận nhắc.",
            "Giữ nhỏ hơn số giờ để trả lời để nhà cung cấp được nhắc trước khi yêu cầu quá hạn.",
            "Giá trị ban đầu 12 giờ (một nửa của 24 giờ để trả lời).",
        ),
    ),
    "supplier_request_reminder_every_hours": _g(
        (
            "How many hours pass between two reminders of a booking request the supplier has still not answered "
            "(each reminder is an e-mail to the supplier and a notification to the staff).",
            "Fewer reminder e-mails and notifications; a silent supplier is chased less often.",
            "A silent supplier is chased more often, with more e-mails and more staff notifications.",
            "Raise it when suppliers complain about repeated e-mails; lower it when answers are urgent.",
            "Starting value 8 hours.",
        ),
        (
            "Khoảng bao nhiêu giờ giữa hai lần nhắc một yêu cầu đặt chỗ nhà cung cấp vẫn chưa trả lời (mỗi lần nhắc "
            "là một e-mail cho nhà cung cấp và một thông báo cho nhân viên).",
            "Ít e-mail nhắc và thông báo hơn; nhà cung cấp im lặng ít bị đôn đốc hơn.",
            "Nhà cung cấp im lặng bị đôn đốc thường xuyên hơn, nhiều e-mail và thông báo hơn.",
            "Tăng khi nhà cung cấp phàn nàn vì bị nhắc nhiều; giảm khi cần trả lời gấp.",
            "Giá trị ban đầu 8 giờ.",
        ),
    ),
    "supplier_request_max_reminders": _g(
        (
            "The most reminders one booking request gets; after the last one no more e-mails go out and the staff "
            "follow up by phone (the overdue notice still comes once at the due time).",
            "Silent suppliers keep getting reminders for longer.",
            "Reminders stop sooner; 0 sends none at all, only the request and the overdue notice.",
            "Lower it when suppliers find the reminders pushy; raise it when requests stay open for days.",
            "Starting value 6 reminders.",
        ),
        (
            "Số lần nhắc nhiều nhất của một yêu cầu đặt chỗ; sau lần cuối không gửi e-mail nữa và nhân viên gọi điện "
            "theo dõi (thông báo quá hạn vẫn đến một lần đúng hạn trả lời).",
            "Nhà cung cấp im lặng tiếp tục bị nhắc lâu hơn.",
            "Ngừng nhắc sớm hơn; 0 là không nhắc lần nào, chỉ có yêu cầu và thông báo quá hạn.",
            "Giảm khi nhà cung cấp thấy bị nhắc quá nhiều; tăng khi yêu cầu để mở nhiều ngày.",
            "Giá trị ban đầu 6 lần nhắc.",
        ),
    ),
    "final_quote_accept_increase_pct": _g(
        (
            "How far the final price may rise above the first quote before the agency must accept it again. When every "
            "supplier confirmed and one confirmed at a new net, AA prices the quote again with the same margin; a "
            "lower price applies at once, a rise above this percentage waits for the agency, which may decline at no "
            "charge.",
            "Small rises apply without asking the agency; AA's price can move up a little without the agency's yes.",
            "More final prices go back to the agency for acceptance; 0 asks for every rise.",
            "Keep it at 0 while agencies are new to final prices; raise it a little once they agree small rises "
            "need no new acceptance.",
            "Starting value 0 % (any rise needs the agency's acceptance).",
        ),
        (
            "Giá cuối được tăng bao nhiêu so với báo giá đầu trước khi đại lý phải chấp nhận lại. Khi mọi nhà cung "
            "cấp đã xác nhận và có nhà cung cấp xác nhận với giá net mới, AA tính lại báo giá với cùng mức lời; giá "
            "giảm áp dụng ngay, giá tăng quá tỷ lệ này chờ đại lý, đại lý có thể từ chối mà không mất phí.",
            "Mức tăng nhỏ áp dụng không cần hỏi đại lý; giá AA có thể tăng nhẹ mà không cần đại lý đồng ý.",
            "Nhiều giá cuối phải gửi lại đại lý để chấp nhận hơn; 0 là hỏi với mọi mức tăng.",
            "Giữ 0 khi đại lý còn mới với giá cuối; tăng nhẹ khi đại lý đồng ý mức tăng nhỏ không cần chấp nhận lại.",
            "Giá trị ban đầu 0 % (mọi mức tăng cần đại lý chấp nhận).",
        ),
    ),
}
