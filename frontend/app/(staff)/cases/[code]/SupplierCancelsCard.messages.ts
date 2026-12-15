// app/(staff)/cases/[code]/SupplierCancelsCard.messages.ts
// AA-1416: the English and Vietnamese text of SupplierCancelsCard.tsx (kit core/i18n.ts). The keys are the English text.
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
    {
      "Told by e-mail": "Told by e-mail",
      "Tell the supplier by hand": "Tell the supplier by hand",
      "{0}: cancellation recorded": (...a: unknown[]) => `${a[0]}: cancellation recorded`,
      "Something went wrong": "Something went wrong",
      "Supplier's fee": "Supplier's fee",
      "Currency": "Currency",
      "Record the supplier's confirmation": "Record the supplier's confirmation",
      "Supplier cancellations": "Supplier cancellations",
      "Confirmed": "Confirmed",
      "Asked": "Asked",
      "Contract fee {0} · passed on to the agency {1} · supplier's fee {2}": (...a: unknown[]) =>
        `Contract fee ${a[0]} · passed on to the agency ${a[1]} · supplier's fee ${a[2]}`,
      "Billed to the agency {0}": (...a: unknown[]) => `Billed to the agency ${a[0]}`,
      "Credited to the agency {0}": (...a: unknown[]) => `Credited to the agency ${a[0]}`,
      "AA net {0}": (...a: unknown[]) => `AA net ${a[0]}`,
      "AA's net is open until every supplier fee is known.": "AA's net is open until every supplier fee is known.",
      "Agency charged {0} in all · supplier fees {1}": (...a: unknown[]) => `Agency charged ${a[0]} in all · supplier fees ${a[1]}`,
      "Not billed: {0} above the booking total. Fix the terms.": (...a: unknown[]) => `Not billed: ${a[0]} above the booking total. Fix the terms.`,
      "Not billed: {0}, under the limit set in Pricing > Policy": (...a: unknown[]) => `Not billed: ${a[0]}, under the limit set in Pricing > Policy`,
    },
    {
      "Told by e-mail": "Đã báo qua e-mail",
      "Tell the supplier by hand": "Báo nhà cung cấp bằng tay",
      "{0}: cancellation recorded": (...a: unknown[]) => `${a[0]}: đã ghi nhận huỷ`,
      "Something went wrong": "Có lỗi xảy ra",
      "Supplier's fee": "Phí của nhà cung cấp",
      "Currency": "Tiền tệ",
      "Record the supplier's confirmation": "Ghi nhận xác nhận của nhà cung cấp",
      "Supplier cancellations": "Huỷ với nhà cung cấp",
      "Confirmed": "Đã xác nhận",
      "Asked": "Đã yêu cầu",
      "Contract fee {0} · passed on to the agency {1} · supplier's fee {2}": (...a: unknown[]) =>
        `Phí theo hợp đồng ${a[0]} · chuyển sang đại lý ${a[1]} · phí nhà cung cấp ${a[2]}`,
      "Billed to the agency {0}": (...a: unknown[]) => `Đã tính cho đại lý ${a[0]}`,
      "Credited to the agency {0}": (...a: unknown[]) => `Đã ghi có cho đại lý ${a[0]}`,
      "AA net {0}": (...a: unknown[]) => `AA còn lại ${a[0]}`,
      "AA's net is open until every supplier fee is known.": "Phần còn lại của AA chưa xác định cho tới khi biết đủ phí nhà cung cấp.",
      "Agency charged {0} in all · supplier fees {1}": (...a: unknown[]) => `Tổng phí tính cho đại lý ${a[0]} · phí nhà cung cấp ${a[1]}`,
      "Not billed: {0} above the booking total. Fix the terms.": (...a: unknown[]) => `Không tính: ${a[0]} vượt tổng tiền booking. Cần sửa điều khoản.`,
      "Not billed: {0}, under the limit set in Pricing > Policy": (...a: unknown[]) => `Không tính: ${a[0]}, dưới mức đặt ở Giá > Chính sách`,
    },
  ),
);
