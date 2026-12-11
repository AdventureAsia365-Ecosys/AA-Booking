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
    # AA-1322 (bk-091): the B2B desk inbox.
    "b2b_desk_hold_ends_soon_hours": _g(
        (
            'A live agency hold that ends within this many hours is listed on the B2B desk inbox as "Hold ends '
            'soon", so staff get the open supplier answers or remind the agency before the agency loses its price '
            "and seats.",
            "Holds show earlier; staff have more time, but the inbox lists more holds at once.",
            "Holds show later; the inbox is shorter, but staff have less time once one appears.",
            "Raise it when holds run out although staff could still have saved them; lower it when the inbox fills "
            "with holds the agencies confirm on their own.",
            "Starting value 24 hours.",
        ),
        (
            'Một giữ chỗ đại lý còn hiệu lực sẽ hết trong chừng này giờ thì hiện trong hộp việc của bàn B2B là "Giữ '
            'chỗ sắp hết", để nhân viên lấy câu trả lời của nhà cung cấp còn thiếu hoặc nhắc đại lý trước khi đại '
            "lý mất giá và chỗ.",
            "Giữ chỗ hiện sớm hơn; nhân viên có thêm thời gian, nhưng hộp việc cùng lúc có nhiều giữ chỗ hơn.",
            "Giữ chỗ hiện muộn hơn; hộp việc ngắn hơn, nhưng nhân viên có ít thời gian hơn khi nó hiện.",
            "Tăng khi giữ chỗ hết hạn dù nhân viên vẫn kịp cứu; giảm khi hộp việc đầy giữ chỗ mà đại lý tự xác nhận.",
            "Giá trị ban đầu 24 giờ.",
        ),
    ),
    # AA-1411 (bk-096): the DMC's answer link.
    "supplier_request_link_answers": _g(
        (
            "The supplier request e-mails and reminders carry a link where the supplier confirms, says it cannot do "
            "it or gives a new price, with no sign-in; its answer moves the booking exactly as a desk entry does.",
            "On: suppliers answer in one click and staff type fewer answers.",
            "Off: the e-mails ask for a reply as before, every link page says to reply, and staff type each answer.",
            "Turn it off at once if links are misused or a supplier reports a wrong answer it did not give; turn it "
            "on again when that is fixed.",
            "Starting value on.",
        ),
        (
            "Email yêu cầu và nhắc nhở gửi nhà cung cấp kèm một đường link để nhà cung cấp xác nhận, báo không làm "
            "được hoặc báo giá mới, không cần đăng nhập; câu trả lời đi đúng luồng như khi nhân viên nhập.",
            "Bật: nhà cung cấp trả lời bằng một cú nhấp, nhân viên nhập ít hơn.",
            "Tắt: email đề nghị trả lời bằng thư như trước, mọi trang link báo hãy trả lời email, nhân viên nhập từng "
            "câu trả lời.",
            "Tắt ngay nếu link bị lạm dụng hoặc nhà cung cấp báo có câu trả lời họ không gửi; bật lại khi đã xử lý.",
            "Giá trị ban đầu bật.",
        ),
    ),
    "supplier_request_link_valid_days": _g(
        (
            "How many days an answer link works after its e-mail went out; it stops sooner when the request is "
            "withdrawn, replaced or its booking is confirmed.",
            "Suppliers can answer or change their answer from an older e-mail for longer.",
            "Old e-mails stop working sooner; a late supplier uses the newest reminder's link or replies.",
            "Raise it when suppliers answer from old e-mails and find the link ended; lower it if old links worry you.",
            "Starting value 14 days.",
        ),
        (
            "Đường link trả lời dùng được bao nhiêu ngày sau khi email được gửi; link dừng sớm hơn khi yêu cầu bị rút, "
            "bị thay hoặc booking đã xác nhận.",
            "Nhà cung cấp có thể trả lời hoặc đổi câu trả lời từ email cũ lâu hơn.",
            "Email cũ hết dùng sớm hơn; nhà cung cấp trả lời muộn dùng link của lần nhắc mới nhất hoặc trả lời thư.",
            "Tăng khi nhà cung cấp trả lời từ email cũ và thấy link đã hết; giảm nếu lo ngại link cũ.",
            "Giá trị ban đầu 14 ngày.",
        ),
    ),
    "supplier_request_link_per_minute": _g(
        (
            "How many times one answer link may open or answer its page in a minute (per API task); every link not "
            "yet opened that minute, real or made up, counts in one shared allowance before the database is read.",
            "Busy suppliers are never slowed, but a misused link can be tried more often.",
            'Misuse is slowed harder, but a supplier who reloads a lot sees "please try again in a minute".',
            "Lower it when the logs show many unknown links; raise it if a supplier sees the wait page in normal use.",
            "Starting value 20 a minute.",
        ),
        (
            "Một đường link trả lời được mở hoặc gửi trả lời bao nhiêu lần mỗi phút (mỗi task API); mọi link chưa "
            "được mở trong phút đó, thật hay bịa, dùng chung một hạn mức, tính trước khi đọc cơ sở dữ liệu.",
            "Nhà cung cấp bận không bao giờ bị chậm, nhưng link bị lạm dụng được thử nhiều lần hơn.",
            'Lạm dụng bị chặn chặt hơn, nhưng nhà cung cấp tải lại nhiều sẽ thấy "vui lòng thử lại sau một phút".',
            "Giảm khi nhật ký có nhiều link không tồn tại; tăng nếu nhà cung cấp gặp trang chờ khi dùng bình thường.",
            "Giá trị ban đầu 20 lần mỗi phút.",
        ),
    ),
}
