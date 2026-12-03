// app/(staff)/b2b-desk/_parts/EntrySupplierStep.messages.ts
// AA-1358: the English and Vietnamese text of EntrySupplierStep.tsx (kit core/i18n.ts).
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
  {
    "AA books only once every supplier of the booking confirmed. Ask them first, record their answers on the Supplier requests tab, then book with the same agency reference.": "AA books only once every supplier of the booking confirmed. Ask them first, record their answers on the Supplier requests tab, then book with the same agency reference.",
    "Ask suppliers first": "Ask suppliers first",
    "Confirmed at a new net": "Confirmed at a new net",
    "Line {0}": (...a: unknown[]) => `Line ${a[0]}`,
    "No supplier to ask": "No supplier to ask",
    "Supplier confirmed": "Supplier confirmed",
    "Supplier declined": "Supplier declined",
    "Supplier not asked": "Supplier not asked",
    "Waiting for supplier": "Waiting for supplier",
    "due": "due",
  },
  {
    "AA books only once every supplier of the booking confirmed. Ask them first, record their answers on the Supplier requests tab, then book with the same agency reference.": "AA chỉ đặt khi mọi nhà cung cấp của booking đã xác nhận. Hãy hỏi họ trước, ghi câu trả lời ở tab Yêu cầu nhà cung cấp, rồi đặt với cùng mã của đại lý.",
    "Ask suppliers first": "Hỏi nhà cung cấp trước",
    "Confirmed at a new net": "Xác nhận với giá net mới",
    "Line {0}": (...a: unknown[]) => `Dòng ${a[0]}`,
    "No supplier to ask": "Không cần hỏi nhà cung cấp",
    "Supplier confirmed": "Nhà cung cấp đã xác nhận",
    "Supplier declined": "Nhà cung cấp từ chối",
    "Supplier not asked": "Chưa hỏi nhà cung cấp",
    "Waiting for supplier": "Đang chờ nhà cung cấp",
    "due": "hạn",
  },
  ),
);
