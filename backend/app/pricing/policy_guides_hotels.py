"""The operator's guides of the hotel contracting parameters (AA-1153, bk-069; :mod:`app.pricing.policy_params_hotels`),
in the shape of :mod:`app.pricing.policy_guides` (split out of it: file size limit). Text only."""

from __future__ import annotations

PARTS = ("what", "raise", "lower", "when", "example")


def _g(en: tuple[str, str, str, str, str], vi: tuple[str, str, str, str, str]) -> dict[str, dict[str, str]]:
    return {"en": dict(zip(PARTS, en, strict=True)), "vi": dict(zip(PARTS, vi, strict=True))}


HOTELS_GUIDES: dict[str, dict[str, dict[str, str]]] = {
    "hotel_match_block_pct": _g(
        (
            "How similar the cleaned names of two hotels (lower case, no accents, no words such as hotel or resort) "
            "must be for Booking to refuse the new one as the same hotel, when they are also close together.",
            "Fewer hotels are refused: two spellings of one hotel are more likely to become two rows, two CIS texts "
            "and two photo sets.",
            "More hotels are refused: two different hotels with close names in one street may need the "
            "administrator to rename one before it can be saved.",
            "Raise it when real, different hotels are refused; lower it when duplicates still get in.",
            "Starting value 85 %.",
        ),
        (
            "Tên đã làm sạch của hai khách sạn (chữ thường, bỏ dấu, bỏ các từ như hotel, resort) phải giống nhau bao "
            "nhiêu để Booking từ chối khách sạn mới vì trùng, khi hai nơi cũng ở gần nhau.",
            "Ít khách sạn bị từ chối hơn: hai cách viết của một khách sạn dễ thành hai dòng, hai bài CIS "
            "và hai bộ ảnh.",
            "Nhiều khách sạn bị từ chối hơn: hai khách sạn khác nhau tên gần giống trên một con phố có thể phải đổi "
            "tên một bên mới lưu được.",
            "Tăng khi khách sạn thật sự khác nhau bị chặn; giảm khi vẫn lọt khách sạn trùng.",
            "Giá trị ban đầu 85 %.",
        ),
    ),
    "hotel_match_block_m": _g(
        (
            "The distance under which two hotels with very similar names are treated as the same hotel and the new "
            "one is refused.",
            "Hotels further apart are refused too: a chain's two branches in one district may be taken for one.",
            "Only hotels very close together are refused: one hotel entered with rough coordinates may slip in twice.",
            "Raise it when coordinates from supplier sheets are rough; lower it for chains with branches close by.",
            "Starting value 300 metres.",
        ),
        (
            "Khoảng cách dưới mức này thì hai khách sạn có tên rất giống nhau được coi là một và khách sạn mới bị từ "
            "chối.",
            "Cả các khách sạn xa hơn cũng bị chặn: hai chi nhánh của một chuỗi trong một quận có thể bị coi là một.",
            "Chỉ chặn khi rất gần: một khách sạn nhập toạ độ phỏng chừng có thể lọt vào hai lần.",
            "Tăng khi toạ độ từ bảng của nhà cung cấp không chính xác; giảm khi chuỗi khách sạn có chi nhánh gần nhau.",
            "Giá trị ban đầu 300 mét.",
        ),
    ),
    "hotel_match_warn_pct": _g(
        (
            'How similar the cleaned names must be for Booking to ask "is this a different hotel?" with a reason '
            "before it saves a hotel at the same place as another.",
            "Fewer questions: possible duplicates are saved without a second look.",
            "More questions: staff give a reason more often for hotels that are clearly different.",
            "Raise it when the question comes up for obviously different hotels; lower it when duplicates are found "
            "later in the list.",
            "Starting value 60 %.",
        ),
        (
            'Tên đã làm sạch phải giống nhau bao nhiêu để Booking hỏi "đây là khách sạn khác?" kèm lý do trước khi '
            "lưu một khách sạn ở cùng nơi với khách sạn khác.",
            "Ít câu hỏi hơn: khách sạn có thể trùng được lưu mà không ai xem lại.",
            "Nhiều câu hỏi hơn: nhân viên phải ghi lý do nhiều lần cho những khách sạn rõ ràng khác nhau.",
            "Tăng khi câu hỏi hiện ra cho khách sạn hiển nhiên khác nhau; giảm khi sau này vẫn thấy khách sạn trùng "
            "trong danh sách.",
            "Giá trị ban đầu 60 %.",
        ),
    ),
    "hotel_match_warn_m": _g(
        (
            "Two hotels at the same place and closer than this distance ask for a reason before the new one is saved, "
            "whatever their names.",
            "The question comes for hotels further apart: more reasons to type in a dense old town.",
            "Only very close hotels ask: a renamed hotel entered again under its new name may slip through.",
            "Raise it when renamed hotels come in twice; lower it in dense places where many hotels sit side by side.",
            "Starting value 1000 metres.",
        ),
        (
            "Hai khách sạn ở cùng nơi và gần hơn khoảng cách này thì phải ghi lý do trước khi lưu khách sạn mới, bất "
            "kể tên.",
            "Câu hỏi hiện ra cả với khách sạn xa hơn: ở phố cổ đông khách sạn phải ghi lý do nhiều hơn.",
            "Chỉ hỏi khi rất gần: một khách sạn đổi tên được nhập lại bằng tên mới có thể lọt qua.",
            "Tăng khi khách sạn đổi tên bị nhập hai lần; giảm ở nơi đông khách sạn sát nhau.",
            "Giá trị ban đầu 1000 mét.",
        ),
    ),
    "hotel_facts_reconfirm_days": _g(
        (
            "How long after the last confirmation of a hotel's facts (from the supplier's sheet, the hotel's website "
            "or a visit) the hotel shows as due for a new confirmation in the hotel list.",
            "Confirmations are asked less often: a closed or renamed hotel stays unnoticed longer.",
            "Confirmations are asked more often: more work for contracting, fresher facts for the CIS texts.",
            "Lower it when suppliers report many changes; raise it when the facts rarely move and the list is noisy.",
            "Starting value 180 days.",
        ),
        (
            "Bao lâu sau lần xác nhận cuối thông tin một khách sạn (từ bảng của nhà cung cấp, website khách sạn hay "
            "một lần đến tận nơi) thì khách sạn hiện là cần xác nhận lại trong danh sách khách sạn.",
            "Ít phải xác nhận lại hơn: khách sạn đóng cửa hay đổi tên lâu bị phát hiện hơn.",
            "Phải xác nhận lại thường hơn: thêm việc cho nhóm hợp đồng, thông tin cho bài CIS mới hơn.",
            "Giảm khi nhà cung cấp báo nhiều thay đổi; tăng khi thông tin ít đổi mà danh sách báo quá nhiều.",
            "Giá trị ban đầu 180 ngày.",
        ),
    ),
    "rate_sheet_jump_warn_pct": _g(
        (
            "A price in an imported rate sheet this much above the same rate of the supplier's previous contract is "
            "flagged in the import preview and must be acknowledged by the person who publishes the contract.",
            "Only big rises are flagged: a typing error that adds a digit may still be caught, smaller mistakes not.",
            "Normal yearly rises are flagged too: the publisher acknowledges more lines.",
            "Lower it when wrong prices reached quotes; raise it when every new season flags normal increases.",
            "Starting value 60 %.",
        ),
        (
            "Một giá trong bảng giá nhập vào cao hơn cùng giá đó ở hợp đồng trước của nhà cung cấp từ mức này trở lên "
            "thì được đánh dấu khi xem trước và người công bố hợp đồng phải xác nhận đã xem.",
            "Chỉ đánh dấu những lần tăng lớn: lỗi gõ thừa một chữ số vẫn bị bắt, lỗi nhỏ hơn thì không.",
            "Cả mức tăng bình thường hằng năm cũng bị đánh dấu: người công bố phải xác nhận nhiều dòng hơn.",
            "Giảm khi giá sai đã lọt vào báo giá; tăng khi mỗi mùa mới đều đánh dấu những lần tăng bình thường.",
            "Giá trị ban đầu 60 %.",
        ),
    ),
    "hotel_default_board": _g(
        (
            "The board (room only, breakfast, half board, full board or all inclusive) a hotel night is priced on "
            "when neither the quote line nor the tour night names one. A DMC rate on exactly this board is taken "
            "first, then a rate with no board, then a rate on another board.",
            "A richer board (HB, FB, AI) by default: quotes include more meals and cost more unless a line asks less.",
            "A lighter board (RO) by default: quotes are cheaper and travellers buy their breakfast unless a line asks "
            "more.",
            "Change it when a market or product line is sold on another board by default; a line or a tour night "
            "that names its board is never changed by it.",
            "Starting value BB (bed and breakfast).",
        ),
        (
            "Chế độ ăn (chỉ phòng, ăn sáng, nửa trọn gói, trọn gói hay bao gồm tất cả) dùng để tính giá một đêm khách "
            "sạn khi cả dòng báo giá lẫn đêm của tour đều không ghi. Giá của nhà cung cấp đúng chế độ này được lấy "
            "trước, rồi giá không ghi chế độ ăn, rồi giá chế độ khác.",
            "Chế độ nhiều bữa hơn (HB, FB, AI) mặc định: báo giá gồm nhiều bữa và đắt hơn, trừ khi dòng hỏi ít hơn.",
            "Chế độ ít bữa hơn (RO) mặc định: báo giá rẻ hơn và khách tự mua bữa sáng, trừ khi dòng hỏi nhiều hơn.",
            "Đổi khi một thị trường hay dòng sản phẩm bán mặc định theo chế độ khác; dòng hay đêm tour đã ghi "
            "chế độ ăn thì không bị ảnh hưởng.",
            "Giá trị ban đầu BB (phòng kèm ăn sáng).",
        ),
    ),
    "allotment_release_days_default": _g(
        (
            "The release days an allotment term gets when the contract form or the rate sheet's Inventory sheet gives "
            "none: the rooms (or seats) of an allotment not sold this many days before a date go back to the "
            "supplier, and a quote for that date is then on request.",
            "Allotment rooms go back to the supplier earlier: late bookings are asked of the supplier more often.",
            "AA keeps allotment rooms closer to the date: more late bookings confirm at once, and AA must tell the "
            "supplier in time when rooms stay unsold.",
            "Set it to what most DMC contracts say; a contract that names its own release days is never changed by it.",
            "Starting value 7 days.",
        ),
        (
            "Số ngày nhả phòng mà một dòng allotment nhận khi biểu mẫu hợp đồng hay sheet Inventory của bảng giá không "
            "ghi: phòng (hay chỗ) của allotment chưa bán trước một ngày từng ấy ngày thì trả lại nhà cung cấp, và báo "
            "giá cho ngày đó thành on request.",
            "Phòng allotment trả lại nhà cung cấp sớm hơn: đặt muộn phải hỏi nhà cung cấp thường hơn.",
            "AA giữ phòng allotment sát ngày hơn: nhiều đặt muộn được xác nhận ngay hơn, và AA phải báo nhà cung cấp "
            "kịp khi phòng không bán được.",
            "Đặt theo mức phần lớn hợp đồng DMC ghi; hợp đồng đã ghi số ngày nhả phòng riêng thì không bị ảnh hưởng.",
            "Giá trị ban đầu 7 ngày.",
        ),
    ),
    "rate_sheet_max_rows": _g(
        (
            "The most rows one rate-sheet workbook may hold: on import the rate rows, the Seasons, Hotel children and "
            "Inventory rows together (and again once a season is expanded into its date ranges); on export a "
            "contract with more rows is refused, so a downloaded sheet always imports back.",
            "Bigger sheets are refused: a large DMC sheet must be split into several contracts.",
            "Bigger sheets are accepted: one import holds the API longer while it checks every row.",
            "Raise it when real DMC sheets are refused for their size; lower it when imports become slow.",
            "Starting value 2000 rows.",
        ),
        (
            "Số dòng tối đa của một file bảng giá: khi nhập là các dòng giá, Seasons, Hotel children và Inventory cộng "
            "lại (và tính lại sau khi một mùa được tách thành các khoảng ngày); khi xuất, hợp đồng nhiều dòng hơn bị "
            "từ chối, để file tải về luôn nhập lại được.",
            "File lớn hơn bị từ chối: bảng giá DMC lớn phải tách thành nhiều hợp đồng.",
            "File lớn hơn được nhận: một lần nhập giữ API lâu hơn trong lúc kiểm từng dòng.",
            "Tăng khi bảng giá DMC thật bị từ chối vì kích thước; giảm khi việc nhập trở nên chậm.",
            "Giá trị ban đầu 2000 dòng.",
        ),
    ),
    "supplier_name_match_pct": _g(
        (
            "How alike a DMC list row's company name must be to a supplier of the same country before the import "
            "calls it a possible duplicate. Names are compared cleaned: no accents, case or punctuation, without "
            "words like Co., Ltd, JSC, Travel or Tours. The person then links the row to that supplier or creates a "
            "new one; the import never merges on its own.",
            "Fewer possible duplicates are shown: a DMC already on file under a slightly different name may be "
            "created twice.",
            "More rows stop as possible duplicates: the person resolves more of them by hand before applying.",
            "Lower it when the same DMCs come back as new under spelling variants; raise it when unrelated names stop "
            "as possible duplicates.",
            "Starting value 85 %.",
        ),
        (
            "Mức giống nhau tối thiểu giữa tên công ty của một dòng trong danh sách DMC và một nhà cung cấp cùng quốc "
            "gia để việc nhập coi là có thể trùng. Tên được so sau khi làm sạch: bỏ dấu, chữ hoa thường, dấu câu và "
            "các từ như Co., Ltd, JSC, Travel, Tours. Người nhập chọn gắn dòng đó vào nhà cung cấp hay tạo mới; việc "
            "nhập không bao giờ tự gộp.",
            "Ít dòng có thể trùng hơn: một DMC đã có dưới tên hơi khác có thể bị tạo hai lần.",
            "Nhiều dòng dừng lại vì có thể trùng hơn: người nhập phải xử lý tay nhiều hơn trước khi áp dụng.",
            "Giảm khi cùng các DMC quay lại thành mới vì cách viết khác; tăng khi các tên không liên quan bị dừng vì "
            "có thể trùng.",
            "Giá trị ban đầu 85 %.",
        ),
    ),
    "supplier_free_mail_domains": _g(
        (
            "E-mail domains that many unrelated companies share (gmail.com, yahoo.com, ...). The DMC list import "
            "matches a row to a supplier by the domain of its contact e-mail only when the domain is not on this "
            "list.",
            "A domain taken off the list starts matching: two DMCs that both use it could be taken for one company.",
            "A company domain added to the list stops matching: rows of that DMC then match by tax code or name only.",
            "Add the public mail services the DMCs of a new market use; never add a company's own domain.",
            "Starting value: 27 common public mail domains.",
        ),
        (
            "Các tên miền e-mail mà nhiều công ty không liên quan cùng dùng (gmail.com, yahoo.com, ...). Việc nhập "
            "danh sách DMC chỉ khớp một dòng với nhà cung cấp theo tên miền e-mail liên hệ khi tên miền không có "
            "trong danh sách này.",
            "Bỏ một tên miền khỏi danh sách thì nó bắt đầu được dùng để khớp: hai DMC cùng dùng có thể bị coi là một "
            "công ty.",
            "Thêm tên miền của một công ty vào danh sách thì nó không còn khớp: các dòng của DMC đó chỉ khớp theo mã "
            "số thuế hay tên.",
            "Thêm các dịch vụ mail công cộng mà DMC của thị trường mới dùng; không bao giờ thêm tên miền riêng của "
            "một công ty.",
            "Giá trị ban đầu: 27 tên miền mail công cộng phổ biến.",
        ),
    ),
}
