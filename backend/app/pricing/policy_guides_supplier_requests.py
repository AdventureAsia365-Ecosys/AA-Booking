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
    "supplier_request_second_reminder_hours": _g(
        (
            "How many hours after a booking request is sent the supplier gets the second reminder e-mail and the "
            "staff a notification, when the supplier has still not answered. No reminder goes out at or after the "
            "hours to answer: then the staff get the overdue alert instead.",
            "The second reminder comes later, closer to the due time; a silent supplier has less time left to react.",
            "The second reminder comes sooner after the first; suppliers get two e-mails in a shorter time.",
            "Keep it after the first reminder and before the hours to answer, or the supplier gets only one reminder.",
            "Starting value 20 hours (reminders at 12 and 20 hours, the overdue alert at 24 hours).",
        ),
        (
            "Bao nhiêu giờ sau khi gửi yêu cầu đặt chỗ thì nhà cung cấp nhận e-mail nhắc lần hai và nhân viên nhận "
            "thông báo, khi nhà cung cấp vẫn chưa trả lời. Không nhắc lúc hoặc sau hạn trả lời: khi đó nhân viên "
            "nhận cảnh báo quá hạn.",
            "Lần nhắc hai đến muộn hơn, gần hạn trả lời hơn; nhà cung cấp im lặng còn ít thời gian phản hồi hơn.",
            "Lần nhắc hai đến sớm hơn sau lần đầu; nhà cung cấp nhận hai e-mail trong thời gian ngắn hơn.",
            "Giữ sau lần nhắc đầu và trước số giờ để trả lời, nếu không nhà cung cấp chỉ được nhắc một lần.",
            "Giá trị ban đầu 20 giờ (nhắc lúc 12 và 20 giờ, cảnh báo quá hạn lúc 24 giờ).",
        ),
    ),
    "supplier_request_reminder_every_hours": _g(
        (
            "How many hours pass between two reminders after the second one, while the answer is not yet due (each "
            "reminder is an e-mail to the supplier and a notification to the staff). With 24 hours to answer and the "
            "second reminder at 20 hours it sends nothing more.",
            "Fewer reminder e-mails and notifications; a silent supplier is chased less often.",
            "A silent supplier is chased more often, with more e-mails and more staff notifications.",
            "It matters only when the hours to answer are long (for example 48); raise it when suppliers complain "
            "about repeated e-mails.",
            "Starting value 8 hours.",
        ),
        (
            "Khoảng bao nhiêu giờ giữa hai lần nhắc sau lần nhắc thứ hai, khi chưa tới hạn trả lời (mỗi lần nhắc là "
            "một e-mail cho nhà cung cấp và một thông báo cho nhân viên). Với 24 giờ để trả lời và lần nhắc hai lúc 20 "
            "giờ thì không gửi thêm lần nào.",
            "Ít e-mail nhắc và thông báo hơn; nhà cung cấp im lặng ít bị đôn đốc hơn.",
            "Nhà cung cấp im lặng bị đôn đốc thường xuyên hơn, nhiều e-mail và thông báo hơn.",
            "Chỉ có tác dụng khi số giờ để trả lời dài (ví dụ 48); tăng khi nhà cung cấp phàn nàn vì bị nhắc nhiều.",
            "Giá trị ban đầu 8 giờ.",
        ),
    ),
    "supplier_request_max_reminders": _g(
        (
            "The most reminders one booking request gets, the automatic ones and the staff's 'remind now' together; "
            "after the last one no more e-mails go out and the staff follow up by phone (the overdue notice still "
            "comes once at the due time).",
            "Silent suppliers keep getting reminders for longer.",
            "Reminders stop sooner; 0 sends none at all, only the request and the overdue notice.",
            "Lower it when suppliers find the reminders pushy; raise it when requests stay open for days.",
            "Starting value 6 reminders.",
        ),
        (
            "Số lần nhắc nhiều nhất của một yêu cầu đặt chỗ, gồm cả nhắc tự động và nhắc ngay của nhân viên; sau lần "
            "cuối không gửi e-mail nữa và nhân viên gọi điện theo dõi (thông báo quá hạn vẫn đến một lần đúng hạn trả "
            "lời).",
            "Nhà cung cấp im lặng tiếp tục bị nhắc lâu hơn.",
            "Ngừng nhắc sớm hơn; 0 là không nhắc lần nào, chỉ có yêu cầu và thông báo quá hạn.",
            "Giảm khi nhà cung cấp thấy bị nhắc quá nhiều; tăng khi yêu cầu để mở nhiều ngày.",
            "Giá trị ban đầu 6 lần nhắc.",
        ),
    ),
    "final_quote_free_cancel_increase_pct": _g(
        (
            "How far AA's final price may rise above the price the agency held at before the agency may cancel the "
            "booking at no charge. The new price always applies at once and the agency is told; a rise after the "
            "hold above this percentage also gives the agency a free cancellation (EU / UK package travel rules use "
            "8 %).",
            "Fewer rises give a free cancellation; AA keeps more cancellation fees when prices rise a little more.",
            "More rises give a free cancellation; agencies are better protected and AA may lose more bookings at "
            "no fee.",
            "It cannot be set above 8 %, the legal maximum; lower it for a market only on the lawyer's advice.",
            "Starting value 8 % (a rise of more than 8 % after the hold allows a free cancellation).",
        ),
        (
            "Giá cuối của AA được tăng bao nhiêu so với giá đại lý đã giữ chỗ trước khi đại lý được huỷ booking "
            "miễn phí. Giá mới luôn áp dụng ngay và đại lý được báo; giá tăng sau khi giữ chỗ quá tỷ lệ này còn cho "
            "đại lý quyền huỷ miễn phí (luật du lịch trọn gói EU / UK dùng mức 8 %).",
            "Ít lần tăng giá cho quyền huỷ miễn phí hơn; AA giữ được nhiều phí huỷ hơn khi giá tăng nhẹ.",
            "Nhiều lần tăng giá cho quyền huỷ miễn phí hơn; đại lý được bảo vệ hơn và AA có thể mất nhiều booking "
            "không thu phí hơn.",
            "Giữ bằng hoặc thấp hơn mức luật ở thị trường của đại lý; chỉ đổi theo tư vấn của luật sư.",
            "Giá trị ban đầu 8 % (giá tăng hơn 8 % sau khi giữ chỗ cho quyền huỷ miễn phí).",
        ),
    ),
}
