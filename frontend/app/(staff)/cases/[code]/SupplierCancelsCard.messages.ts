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
    },
  ),
);
