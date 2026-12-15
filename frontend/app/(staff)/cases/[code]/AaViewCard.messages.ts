// app/(staff)/cases/[code]/AaViewCard.messages.ts
// AA-1365, AA-1416: the English and Vietnamese text of AaViewCard.tsx (kit core/i18n.ts). The keys are the English text.
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
    {
      "What this cancel means for AA": "What this cancel means for AA",
      "Agency fee {0}": (...a: unknown[]) => `Agency fee ${a[0]}`,
      "the agency's own policy": "the agency's own policy",
      "the tour's policy": "the tour's policy",
      "the default policy": "the default policy",
      "the higher of the policy fee and the supplier fees": "the higher of the policy fee and the supplier fees",
      "the supplier fees plus the policy fee": "the supplier fees plus the policy fee",
      "Policy fee {0}, supplier fees passed on {1}: {2}": (...a: unknown[]) =>
        `Policy fee ${a[0]}, supplier fees passed on ${a[1]}: ${a[2]}`,
      "No supplier holds anything for this booking yet.": "No supplier holds anything for this booking yet.",
      "Not confirmed by the supplier: no fee": "Not confirmed by the supplier: no fee",
      "No net on file: a contract mismatch to fix": "No net on file: a contract mismatch to fix",
      "No cancellation tiers on the contract: a contract mismatch to fix":
        "No cancellation tiers on the contract: a contract mismatch to fix",
      "{0} ({1} %, {2} days before)": (...a: unknown[]) => `${a[0]} (${a[1]} %, ${a[2]} days before)`,
      "{0}, passed on {1}": (...a: unknown[]) => `${a[0]}, passed on ${a[1]}`,
      "AA keeps {0}": (...a: unknown[]) => `AA keeps ${a[0]}`,
      "{0} USD after the supplier fees": (...a: unknown[]) => `${a[0]} USD after the supplier fees`,
      "AA's net is open until every supplier fee is known.": "AA's net is open until every supplier fee is known.",
      "Contract mismatch": "Contract mismatch",
      "Supplier fees exceed the booking total by {0}: fix the agency or supplier terms.": (...a: unknown[]) =>
        `Supplier fees exceed the booking total by ${a[0]}: fix the agency or supplier terms.`,
      "A supplier fee cannot be passed on to the agency: fix the supplier's contract terms.":
        "A supplier fee cannot be passed on to the agency: fix the supplier's contract terms.",
    },
    {
      "What this cancel means for AA": "Lần huỷ này với AA",
      "Agency fee {0}": (...a: unknown[]) => `Phí đại lý ${a[0]}`,
      "the agency's own policy": "chính sách riêng của đại lý",
      "the tour's policy": "chính sách của tour",
      "the default policy": "chính sách mặc định",
      "the higher of the policy fee and the supplier fees": "mức cao hơn giữa phí theo chính sách và phí nhà cung cấp",
      "the supplier fees plus the policy fee": "phí nhà cung cấp cộng phí theo chính sách",
      "Policy fee {0}, supplier fees passed on {1}: {2}": (...a: unknown[]) =>
        `Phí theo chính sách ${a[0]}, phí nhà cung cấp chuyển sang đại lý ${a[1]}: ${a[2]}`,
      "No supplier holds anything for this booking yet.": "Chưa nhà cung cấp nào giữ gì cho booking này.",
      "Not confirmed by the supplier: no fee": "Nhà cung cấp chưa xác nhận: không phí",
      "No net on file: a contract mismatch to fix": "Chưa có giá net: hợp đồng lệch, cần sửa",
      "No cancellation tiers on the contract: a contract mismatch to fix":
        "Hợp đồng chưa có bậc phí huỷ: hợp đồng lệch, cần sửa",
      "{0} ({1} %, {2} days before)": (...a: unknown[]) => `${a[0]} (${a[1]} %, trước ${a[2]} ngày)`,
      "{0}, passed on {1}": (...a: unknown[]) => `${a[0]}, chuyển sang đại lý ${a[1]}`,
      "AA keeps {0}": (...a: unknown[]) => `AA giữ lại ${a[0]}`,
      "{0} USD after the supplier fees": (...a: unknown[]) => `${a[0]} USD sau phí nhà cung cấp`,
      "AA's net is open until every supplier fee is known.": "Chưa tính được phần AA giữ lại khi còn phí nhà cung cấp chưa rõ.",
      "Contract mismatch": "Lệch điều khoản hợp đồng",
      "Supplier fees exceed the booking total by {0}: fix the agency or supplier terms.": (...a: unknown[]) =>
        `Phí nhà cung cấp vượt giá trị đặt chỗ ${a[0]}: sửa điều khoản của đại lý hoặc nhà cung cấp.`,
      "A supplier fee cannot be passed on to the agency: fix the supplier's contract terms.":
        "Không chuyển được một khoản phí nhà cung cấp sang đại lý: sửa điều khoản hợp đồng của nhà cung cấp.",
    },
  ),
);
