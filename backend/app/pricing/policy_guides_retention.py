"""The operator's guides of the AA-1475 retention parameters (bk-112): the same shape and rules as
:mod:`app.pricing.policy_guides`, which merges them.
"""

from __future__ import annotations

RETENTION_GUIDES: dict[str, dict[str, dict[str, str]]] = {
    "retention_notification_read_days": {
        "en": {
            "what": "Days a notification is kept after a staff member last read it, before it is deleted. Must not be "
            "longer than the unread window.",
            "raise": "Staff can look back further at read notifications; the personal text in them is kept longer.",
            "lower": "Read notifications disappear sooner; less personal text is kept.",
            "when": "Change it when staff miss old notifications or the privacy policy names another window.",
            "example": "Starting value 90 days.",
        },
        "vi": {
            "what": "Số ngày một thông báo được giữ sau lần đọc gần nhất của nhân viên, sau đó bị xoá. Không được dài "
            "hơn thời hạn của thông báo chưa đọc.",
            "raise": "Nhân viên xem lại thông báo đã đọc lâu hơn; nội dung cá nhân trong đó bị giữ lâu hơn.",
            "lower": "Thông báo đã đọc biến mất sớm hơn; ít nội dung cá nhân được giữ hơn.",
            "when": "Đổi khi nhân viên cần thông báo cũ hơn hoặc chính sách quyền riêng tư nêu thời hạn khác.",
            "example": "Giá trị ban đầu 90 ngày.",
        },
    },
    "retention_notification_unread_days": {
        "en": {
            "what": "Days a notification nobody has read is kept before it is deleted. Must not be shorter than the "
            "read window.",
            "raise": "A missed notification can still be found later; its personal text is kept longer.",
            "lower": "Missed notifications disappear sooner.",
            "when": "Change it when notifications stay unread for long periods or the privacy policy names another "
            "window.",
            "example": "Starting value 180 days.",
        },
        "vi": {
            "what": "Số ngày một thông báo chưa ai đọc được giữ trước khi bị xoá. Không được ngắn hơn thời hạn của "
            "thông báo đã đọc.",
            "raise": "Thông báo bị bỏ sót vẫn tìm lại được lâu hơn; nội dung cá nhân bị giữ lâu hơn.",
            "lower": "Thông báo bị bỏ sót biến mất sớm hơn.",
            "when": "Đổi khi thông báo thường để lâu chưa đọc hoặc chính sách quyền riêng tư nêu thời hạn khác.",
            "example": "Giá trị ban đầu 180 ngày.",
        },
    },
    "retention_case_text_days": {
        "en": {
            "what": "Days after the later of the trip end and the last change that the free text of a closed or never "
            "sold trip case is kept: notes, inquiry text, status notes and supplier booking notes. The case, "
            "its versions and its money stay.",
            "raise": "The text stays available longer for a late complaint or a supplier dispute; personal data is "
            "kept longer.",
            "lower": "The text is redacted sooner and cannot be brought back; a late dispute has less to go on.",
            "when": "Change it when the claim period or an agency contract names another window.",
            "example": "Starting value 365 days. A case with an unpaid invoice or bill is never redacted.",
        },
        "vi": {
            "what": "Số ngày, tính từ mốc muộn hơn giữa ngày kết thúc chuyến và lần sửa cuối, mà phần chữ tự do của "
            "hồ sơ chuyến đã đóng hoặc chưa từng bán được giữ: ghi chú, nội dung yêu cầu, ghi chú trạng thái "
            "và ghi chú booking nhà cung cấp. Hồ sơ, các phiên bản và phần tiền vẫn giữ.",
            "raise": "Phần chữ được giữ lâu hơn khi có khiếu nại muộn hoặc tranh chấp với nhà cung cấp; dữ liệu cá "
            "nhân bị giữ lâu hơn.",
            "lower": "Phần chữ bị che sớm hơn và không lấy lại được; tranh chấp muộn có ít căn cứ hơn.",
            "when": "Đổi khi thời hạn khiếu nại hoặc hợp đồng với đại lý nêu thời hạn khác.",
            "example": "Giá trị ban đầu 365 ngày. Hồ sơ còn hoá đơn chưa trả không bao giờ bị che.",
        },
    },
    "retention_audit_redact_days": {
        "en": {
            "what": "Days the old and new values of trip case entries in the audit log are kept. The entry itself "
            "(who, what, when) stays; money and approval entries keep their values.",
            "raise": "Reviews can see the exact change further back; personal data in it is kept longer.",
            "lower": "Values are redacted sooner and cannot be brought back; only who, what and when remain.",
            "when": "Change it when reviews need to look back further or the privacy policy names another window.",
            "example": "Starting value 730 days, two yearly reviews.",
        },
        "vi": {
            "what": "Số ngày giá trị cũ và mới của các dòng nhật ký về hồ sơ chuyến được giữ. Dòng nhật ký (ai, việc "
            "gì, khi nào) vẫn còn; dòng về tiền và phê duyệt giữ nguyên giá trị.",
            "raise": "Khi rà soát xem được thay đổi chính xác xa hơn; dữ liệu cá nhân trong đó bị giữ lâu hơn.",
            "lower": "Giá trị bị che sớm hơn và không lấy lại được; chỉ còn ai, việc gì và khi nào.",
            "when": "Đổi khi việc rà soát cần xem xa hơn hoặc chính sách quyền riêng tư nêu thời hạn khác.",
            "example": "Giá trị ban đầu 730 ngày, bằng hai kỳ rà soát hằng năm.",
        },
    },
    "retention_notifications_dry_run": {
        "en": {
            "what": "Keeps the daily notification clean-up a dry run: it counts what is past its window and changes "
            "nothing.",
            "raise": "On: every run only counts, whoever starts it.",
            "lower": "Off: an administrator can start a live run with an approved number of rows; daily runs follow "
            "once it has succeeded. Deleted notifications cannot be brought back.",
            "when": "Switch it off only after the tech lead has read the dry-run count and approved the first live "
            "run; switch it on to stop the clean-up at once.",
            "example": "Starting value on.",
        },
        "vi": {
            "what": "Giữ việc dọn thông báo hằng ngày ở chế độ chạy thử: chỉ đếm phần đã quá thời hạn, không đổi gì.",
            "raise": "Bật: mọi lần chạy chỉ đếm, bất kể ai khởi động.",
            "lower": "Tắt: quản trị viên có thể chạy thật với số dòng đã duyệt; các lần chạy hằng ngày theo sau khi "
            "lần đó thành công. Thông báo đã xoá không lấy lại được.",
            "when": "Chỉ tắt sau khi tech lead đã đọc số đếm chạy thử và duyệt lần chạy thật đầu tiên; bật để dừng "
            "việc dọn ngay.",
            "example": "Giá trị ban đầu là bật.",
        },
    },
    "retention_case_text_dry_run": {
        "en": {
            "what": "Keeps the daily trip case text clean-up a dry run: it counts what is past its window and changes "
            "nothing.",
            "raise": "On: every run only counts, whoever starts it.",
            "lower": "Off: an administrator can start a live run with an approved number of rows; daily runs follow "
            "once it has succeeded. Redacted text cannot be brought back.",
            "when": "Switch it off only after the tech lead has read the dry-run count and approved the first live "
            "run; switch it on to stop the clean-up at once. Check for a legal hold first.",
            "example": "Starting value on.",
        },
        "vi": {
            "what": "Giữ việc dọn phần chữ của hồ sơ chuyến hằng ngày ở chế độ chạy thử: chỉ đếm phần đã quá thời "
            "hạn, không đổi gì.",
            "raise": "Bật: mọi lần chạy chỉ đếm, bất kể ai khởi động.",
            "lower": "Tắt: quản trị viên có thể chạy thật với số dòng đã duyệt; các lần chạy hằng ngày theo sau khi "
            "lần đó thành công. Phần chữ đã che không lấy lại được.",
            "when": "Chỉ tắt sau khi tech lead đã đọc số đếm chạy thử và duyệt lần chạy thật đầu tiên; bật để dừng "
            "việc dọn ngay. Kiểm lệnh giữ dữ liệu pháp lý trước.",
            "example": "Giá trị ban đầu là bật.",
        },
    },
    "retention_audit_dry_run": {
        "en": {
            "what": "Keeps the daily audit value clean-up a dry run: it counts what is past its window and changes "
            "nothing.",
            "raise": "On: every run only counts, whoever starts it.",
            "lower": "Off: an administrator can start a live run with an approved number of rows; daily runs follow "
            "once it has succeeded. Redacted values cannot be brought back.",
            "when": "Switch it off only after the tech lead has read the dry-run count and approved the first live "
            "run; switch it on to stop the clean-up at once. Check for a legal hold first.",
            "example": "Starting value on.",
        },
        "vi": {
            "what": "Giữ việc dọn giá trị nhật ký hằng ngày ở chế độ chạy thử: chỉ đếm phần đã quá thời hạn, không "
            "đổi gì.",
            "raise": "Bật: mọi lần chạy chỉ đếm, bất kể ai khởi động.",
            "lower": "Tắt: quản trị viên có thể chạy thật với số dòng đã duyệt; các lần chạy hằng ngày theo sau khi "
            "lần đó thành công. Giá trị đã che không lấy lại được.",
            "when": "Chỉ tắt sau khi tech lead đã đọc số đếm chạy thử và duyệt lần chạy thật đầu tiên; bật để dừng "
            "việc dọn ngay. Kiểm lệnh giữ dữ liệu pháp lý trước.",
            "example": "Giá trị ban đầu là bật.",
        },
    },
}
