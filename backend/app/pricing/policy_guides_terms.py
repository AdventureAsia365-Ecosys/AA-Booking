"""The operator's guides of the AA defaults that contract-driven terms override (root ADR 0024, bk-087), in the shape of
:mod:`app.pricing.policy_guides` (split out of it: file size limit). Text only."""

from __future__ import annotations

PARTS = ("what", "raise", "lower", "when", "example")


def _g(en: tuple[str, str, str, str, str], vi: tuple[str, str, str, str, str]) -> dict[str, dict[str, str]]:
    return {"en": dict(zip(PARTS, en, strict=True)), "vi": dict(zip(PARTS, vi, strict=True))}


TERMS_GUIDES: dict[str, dict[str, dict[str, str]]] = {
    "b2b_hold_after_price_change_hours": _g(
        (
            "How many hours an agency keeps its hold after a supplier's confirmed net changes its price, so it can ask "
            "its client before it confirms or lets the hold go. It never runs past the DMC's stated price hold. The "
            "supplier contract pages compare each DMC's price hold with this value.",
            "Agencies get more time to ask their clients; a DMC that holds its new price for less time is flagged on "
            "its contract.",
            "Agencies must decide faster after a price change; fewer DMC contracts are flagged.",
            "Change it when agencies often run out of time after a price change (raise it), or DMCs will not hold a "
            "new price that long (lower it).",
            "Starting value 48 hours.",
        ),
        (
            "Đại lý được giữ chỗ thêm bao nhiêu giờ sau khi giá xác nhận của nhà cung cấp làm đổi giá, để hỏi khách "
            "trước khi xác nhận hoặc nhả giữ chỗ. Không bao giờ quá thời gian DMC cam kết giữ giá. Trang hợp đồng nhà "
            "cung cấp so thời gian giữ giá của từng DMC với giá trị này.",
            "Đại lý có thêm thời gian hỏi khách; DMC giữ giá mới ngắn hơn sẽ bị cảnh báo trên hợp đồng.",
            "Đại lý phải quyết nhanh hơn sau khi đổi giá; ít hợp đồng DMC bị cảnh báo hơn.",
            "Đổi khi đại lý thường hết giờ sau khi đổi giá (tăng), hoặc DMC không chịu giữ giá mới lâu như vậy (giảm).",
            "Giá trị ban đầu 48 giờ.",
        ),
    ),
    "b2b_auto_accept_full_confirm": _g(
        (
            "Whether an on-request line of a confirmed agency booking is accepted with no staff step once every "
            "supplier of the line confirmed it. A DMC contract may set its own answer; this is the answer when it "
            "sets none.",
            "Switched on: lines confirmed in full by their suppliers are accepted at once and leave the desk.",
            "Switched off: every such line waits for a staff member to accept it on the desk.",
            "Switch it off when supplier confirmations need a staff check before the agency is told; keep it on "
            "while DMC confirmations are reliable.",
            "Starting value on.",
        ),
        (
            "Một dòng chờ xác nhận của booking đại lý đã xác nhận có được tự chấp nhận, không cần nhân viên, khi mọi "
            "nhà cung cấp của dòng đã xác nhận hay không. Hợp đồng DMC có thể đặt câu trả lời riêng; đây là câu trả "
            "lời khi hợp đồng để trống.",
            "Bật: các dòng được nhà cung cấp xác nhận đủ sẽ được chấp nhận ngay và rời bàn xử lý.",
            "Tắt: mọi dòng như vậy chờ nhân viên chấp nhận trên bàn xử lý.",
            "Tắt khi xác nhận của nhà cung cấp cần nhân viên kiểm trước khi báo đại lý; giữ bật khi xác nhận của DMC "
            "đáng tin.",
            "Giá trị ban đầu bật.",
        ),
    ),
    "b2b_voucher_release_days_before": _g(
        (
            "How many days before the first service of an agency booking the agency can download its traveller "
            "vouchers. The booking must also be paid in full and every supplier must have confirmed. Before that the "
            "agency sees when the vouchers will come; staff can always preview them.",
            "The agency gets its vouchers earlier, so the travellers can plan sooner; the places of service are known "
            "earlier too.",
            "The agency gets its vouchers closer to departure, which limits booking around AA directly with a place.",
            "Change it when agencies need vouchers earlier for visas or trip documents (raise it), or AA sees bookings "
            "go around it (lower it).",
            "Starting value 7 days.",
        ),
        (
            "Đại lý tải được voucher cho khách bao nhiêu ngày trước dịch vụ đầu tiên của booking. Booking cũng phải "
            "được trả đủ và mọi nhà cung cấp đã xác nhận. Trước đó đại lý thấy ngày voucher sẽ có; nhân viên luôn xem "
            "trước được.",
            "Đại lý nhận voucher sớm hơn để khách chuẩn bị; nơi cung cấp dịch vụ cũng lộ ra sớm hơn.",
            "Đại lý nhận voucher sát ngày đi hơn, hạn chế việc đặt thẳng với nơi cung cấp, bỏ qua AA.",
            "Đổi khi đại lý cần voucher sớm cho visa hay giấy tờ chuyến đi (tăng), hoặc AA thấy booking bị đặt "
            "vòng qua (giảm).",
            "Giá trị ban đầu 7 ngày.",
        ),
    ),
}
