// ui/booking/ProposeFormDrawer.messages.ts
// AA-1241: the English and Vietnamese text of ProposeFormDrawer.tsx (kit core/i18n.ts), the Booking words for who may
// approve a pricing change. The keys are the English text; the phrasebook registers the Vietnamese side.
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
  {
    "Another staff member with pricing rights approves it before it is used. You cannot approve your own.":
      "Another staff member with pricing rights approves it before it is used. You cannot approve your own.",
  },
  {
    "Another staff member with pricing rights approves it before it is used. You cannot approve your own.":
      "Một nhân viên khác có quyền giá duyệt trước khi thay đổi được dùng. Bạn không tự duyệt được đề xuất của mình.",
  },
  ),
);
