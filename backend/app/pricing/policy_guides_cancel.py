"""Guides (EN / VI) of the agency cancellation fee rule (AA-1416, bk-098; :mod:`app.pricing.policy_params_cancel`).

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
            "tiers is passed on: max_policy_or_supplier charges the higher of the agency's own fee (its "
            "cancellation schedule) and the supplier fees; supplier_plus_policy charges the supplier fees plus "
            "the agency's own fee as AA's fee. Either way AA never pays a supplier fee out of its own margin.",
            "Choose supplier_plus_policy: AA keeps its own fee on top of every supplier fee; agencies pay more.",
            "Choose max_policy_or_supplier: the agency pays its schedule fee, or the supplier fees when they are "
            "higher; AA's own fee shrinks to what is left over.",
            "Change it when the business owner decides how agency cancellation terms relate to the DMC terms.",
            "Starting value max_policy_or_supplier (tech lead decision S312, until the business owner picks).",
        ),
        (
            "Phí huỷ của đại lý bù phí mà nhà cung cấp (DMC) tính cho AA khi huỷ như thế nào. Khi đại lý huỷ, mọi "
            "booking DMC của hồ sơ cũng bị huỷ và phí của từng DMC theo bậc huỷ trong hợp đồng được chuyển sang đại "
            "lý: max_policy_or_supplier tính mức cao hơn giữa phí riêng của đại lý (bảng phí huỷ) và tổng phí nhà "
            "cung cấp; supplier_plus_policy tính tổng phí nhà cung cấp cộng phí riêng của đại lý làm phí của AA. Cách "
            "nào thì AA cũng không bao giờ tự trả phí nhà cung cấp bằng lãi của mình.",
            "Chọn supplier_plus_policy: AA giữ phí riêng cộng thêm trên mọi phí nhà cung cấp; đại lý trả nhiều hơn.",
            "Chọn max_policy_or_supplier: đại lý trả phí theo bảng, hoặc phí nhà cung cấp khi phí này cao hơn; phí "
            "riêng của AA chỉ còn phần dư.",
            "Đổi khi chủ doanh nghiệp quyết định điều khoản huỷ của đại lý liên hệ với điều khoản của DMC ra sao.",
            "Giá trị ban đầu max_policy_or_supplier (tech lead chốt S312, tới khi chủ doanh nghiệp chọn).",
        ),
    ),
}
