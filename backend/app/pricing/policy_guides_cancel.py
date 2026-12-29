"""Guides (EN / VI) of the agency cancellation fee rule (AA-1416, bk-098) and of the waive limit of its later
adjustments (AA-1426, bk-099); :mod:`app.pricing.policy_params_cancel`.

Merged into :data:`app.pricing.policy_guides.GUIDES`; the same five parts as every guide (what, raise, lower, when,
example).
"""

from __future__ import annotations

PARTS = ("what", "raise", "lower", "when", "example")


def _g(en: tuple[str, str, str, str, str], vi: tuple[str, str, str, str, str]) -> dict[str, dict[str, str]]:
    return {"en": dict(zip(PARTS, en, strict=True)), "vi": dict(zip(PARTS, vi, strict=True))}


CANCEL_GUIDES: dict[str, dict[str, dict[str, str]]] = {
    "b2b_cancel_fee_rule": _g(
        (
            "How an agency's cancellation fee covers what the suppliers (DMCs) charge AA for the cancel. When an "
            "agency cancels, every DMC booking of the case is cancelled too and each DMC's fee by its contract "
            "tiers is passed on: 'The higher of the two fees' charges the higher of the agency's own fee (its "
            "cancellation schedule) and the supplier fees; 'Supplier fees plus our own fee' charges the supplier fees "
            "plus the agency's own fee as AA's fee. Either way AA never pays a supplier fee out of its own margin.",
            "Choose 'Supplier fees plus our own fee': AA keeps its own fee on top of every supplier fee; "
            "agencies pay more.",
            "Choose 'The higher of the two fees': the agency pays its schedule fee, or the supplier fees when they are "
            "higher; AA's own fee shrinks to what is left over.",
            "Change it when the business owner decides how agency cancellation terms relate to the DMC terms.",
            "Starting value 'The higher of the two fees' (tech lead decision S312, until the business owner picks).",
        ),
        (
            "Phí huỷ của đại lý bù phí mà nhà cung cấp (DMC) tính cho AA khi huỷ như thế nào. Khi đại lý huỷ, mọi "
            "booking DMC của hồ sơ cũng bị huỷ và phí của từng DMC theo bậc huỷ trong hợp đồng được chuyển sang đại "
            "lý: 'Mức cao hơn trong hai loại phí' tính mức cao hơn giữa phí riêng của đại lý (bảng phí huỷ) và tổng "
            "phí nhà cung cấp; 'Phí nhà cung cấp cộng phí riêng của AA' tính tổng phí nhà cung cấp cộng phí riêng của "
            "đại lý làm phí của AA. Cách nào thì AA cũng không bao giờ tự trả phí nhà cung cấp bằng lãi của mình.",
            "Chọn 'Phí nhà cung cấp cộng phí riêng của AA': AA giữ phí riêng cộng thêm trên mọi phí nhà cung cấp; "
            "đại lý trả nhiều hơn.",
            "Chọn 'Mức cao hơn trong hai loại phí': đại lý trả phí theo bảng, hoặc phí nhà cung cấp khi phí này cao "
            "hơn; phí riêng của AA chỉ còn phần dư.",
            "Đổi khi chủ doanh nghiệp quyết định điều khoản huỷ của đại lý liên hệ với điều khoản của DMC ra sao.",
            "Giá trị ban đầu 'Mức cao hơn trong hai loại phí' (tech lead chốt S312, tới khi chủ doanh nghiệp chọn).",
        ),
    ),
    "b2b_cancel_adjustment_waive_limit_usd": _g(
        (
            "A supplier (DMC) often confirms its cancellation fee after the agency was charged. The agency's charge is "
            "then recomputed by the same rule, and an increase goes on its monthly settlement. An increase up to this "
            "amount (in USD, at the booking's rate) is not billed: AA pays it. A decrease is always credited.",
            "Small increases are forgiven; AA pays them out of its own margin.",
            "More increases are billed; at 0 every increase is billed and AA never pays a supplier fee.",
            "Change it when very small settlement lines cost more to explain to agencies than they bring in.",
            "Starting value 0 (tech lead decision S312: AA never absorbs a supplier fee). With 5, an increase of 4.50 "
            "USD is recorded as waived and one of 150 USD is billed in full.",
        ),
        (
            "Nhà cung cấp (DMC) thường xác nhận phí huỷ sau khi đại lý đã bị tính phí. Khi đó phí của đại lý được tính "
            "lại theo đúng quy tắc cũ, phần tăng đưa vào bảng quyết toán tháng. Phần tăng không vượt quá số tiền này "
            "(USD, quy đổi theo tỷ giá của booking) thì không tính: AA trả. Phần giảm luôn được ghi có.",
            "Phần tăng nhỏ được bỏ qua; AA trả bằng lãi của mình.",
            "Tính nhiều phần tăng hơn; ở mức 0 mọi phần tăng đều tính và AA không bao giờ trả phí nhà cung cấp.",
            "Đổi khi các dòng quyết toán rất nhỏ tốn công giải thích với đại lý hơn số tiền thu được.",
            "Giá trị ban đầu 0 (tech lead chốt S312: AA không gánh phí nhà cung cấp). Với mức 5, phần tăng 4.50 USD "
            "được ghi là bỏ qua, phần tăng 150 USD tính đủ.",
        ),
    ),
}
