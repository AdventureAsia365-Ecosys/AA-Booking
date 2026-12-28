// ui/booking/useCaseNote.messages.ts
// AA-1319: the text of useCaseNote.ts. The keys are the English text (kit core/i18n.ts); the phrasebook registers the
// Vietnamese side (ui/local/phrasebook.ts).
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
    {
      "a staff member": "a staff member",
      "Cancelled by the agency": "Cancelled by the agency",
      "Cancelled by the agency's client": "Cancelled by the agency's client",
      "The departure was cancelled": "The departure was cancelled",
      "Agency booking cancelled": "Agency booking cancelled",
      "Agency booking cancelled (other reason)": "Agency booking cancelled (other reason)",
      "Cancellation fee {0} {1} ({2}%)": (...a: unknown[]) => `Cancellation fee ${a[0]} ${a[1]} (${a[2]}%)`,
      "Cancellation fee {0} {1} (schedule {2}% = {3}, supplier fees passed on {4})": (...a: unknown[]) => `Cancellation fee ${a[0]} ${a[1]} (schedule ${a[2]}% = ${a[3]}, supplier fees passed on ${a[4]})`,
    },
    {
      "a staff member": "một nhân viên",
      "Cancelled by the agency": "Đại lý huỷ",
      "Cancelled by the agency's client": "Khách của đại lý huỷ",
      "The departure was cancelled": "Chuyến khởi hành bị huỷ",
      "Agency booking cancelled": "Booking đại lý đã huỷ",
      "Agency booking cancelled (other reason)": "Booking đại lý bị huỷ (lý do khác)",
      "Cancellation fee {0} {1} ({2}%)": (...a: unknown[]) => `Phí huỷ ${a[0]} ${a[1]} (${a[2]}%)`,
      "Cancellation fee {0} {1} (schedule {2}% = {3}, supplier fees passed on {4})": (...a: unknown[]) => `Phí huỷ ${a[0]} ${a[1]} (theo biểu phí ${a[2]}% = ${a[3]}, phí nhà cung cấp chuyển sang ${a[4]})`,
    },
  ),
);
