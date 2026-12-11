// app/(staff)/cases/[code]/AaViewCard.messages.ts
// AA-1365: the English and Vietnamese text of AaViewCard.tsx (kit core/i18n.ts). The keys are the English text.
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
      "No supplier holds anything for this booking yet.": "No supplier holds anything for this booking yet.",
      "Not confirmed by the supplier: no fee": "Not confirmed by the supplier: no fee",
      "No net on file: enter the supplier's fee by hand": "No net on file: enter the supplier's fee by hand",
      "No cancellation tiers on the contract: enter the supplier's fee by hand":
        "No cancellation tiers on the contract: enter the supplier's fee by hand",
      "{0} ({1} %, {2} days before)": (...a: unknown[]) => `${a[0]} (${a[1]} %, ${a[2]} days before)`,
      "AA loses {0}": (...a: unknown[]) => `AA loses ${a[0]}`,
      "AA keeps {0}": (...a: unknown[]) => `AA keeps ${a[0]}`,
      "{0} USD after the supplier fees": (...a: unknown[]) => `${a[0]} USD after the supplier fees`,
      "AA's net is open until every supplier fee is known.": "AA's net is open until every supplier fee is known.",
    },
    {
      "What this cancel means for AA": "Lần huỷ này với AA",
      "Agency fee {0}": (...a: unknown[]) => `Phí đại lý ${a[0]}`,
      "the agency's own policy": "chính sách riêng của đại lý",
      "the tour's policy": "chính sách của tour",
      "the default policy": "chính sách mặc định",
      "No supplier holds anything for this booking yet.": "Chưa nhà cung cấp nào giữ gì cho booking này.",
      "Not confirmed by the supplier: no fee": "Nhà cung cấp chưa xác nhận: không phí",
      "No net on file: enter the supplier's fee by hand": "Chưa có giá net: nhập phí của nhà cung cấp bằng tay",
      "No cancellation tiers on the contract: enter the supplier's fee by hand":
        "Hợp đồng chưa có bậc phí huỷ: nhập phí của nhà cung cấp bằng tay",
      "{0} ({1} %, {2} days before)": (...a: unknown[]) => `${a[0]} (${a[1]} %, trước ${a[2]} ngày)`,
      "AA loses {0}": (...a: unknown[]) => `AA lỗ ${a[0]}`,
      "AA keeps {0}": (...a: unknown[]) => `AA giữ lại ${a[0]}`,
      "{0} USD after the supplier fees": (...a: unknown[]) => `${a[0]} USD sau phí nhà cung cấp`,
      "AA's net is open until every supplier fee is known.": "Chưa tính được phần AA giữ lại khi còn phí nhà cung cấp chưa rõ.",
    },
  ),
);
