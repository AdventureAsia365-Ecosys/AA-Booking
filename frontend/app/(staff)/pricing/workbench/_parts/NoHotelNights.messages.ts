// app/(staff)/pricing/workbench/_parts/NoHotelNights.messages.ts
// AA-1149: the English and Vietnamese text of NoHotelNights.tsx (kit core/i18n.ts). The keys are the English text;
// the phrasebook registers the Vietnamese side for text kept in module-level tables (ui/local/phrasebook.ts).
// AA-1258: the grouped night lines and the "Mark nights that need no hotel" toggle.
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
  {
    "Could not save": "Could not save",
    "Saved": "Saved",
    "Why": "Why",
    "Why do these nights need no hotel?": "Why do these nights need no hotel?",
    "{0} / at least {1} characters": (...a: unknown[]) => `${a[0]} / at least ${a[1]} characters`,
    "Save nights": "Save nights",
    "Can agencies buy it?": "Can agencies buy it?",
    "Night {0}": (...a: unknown[]) => `Night ${a[0]}`,
    "Nights {0} to {1} have no hotel": (...a: unknown[]) => `Nights ${a[0]} to ${a[1]} have no hotel`,
    "No hotel needed: nights {0}": (...a: unknown[]) => `No hotel needed: nights ${a[0]}`,
    "No night is marked as needing no hotel": "No night is marked as needing no hotel",
    "Mark nights that need no hotel": "Mark nights that need no hotel",
    "Show nights": "Show nights",
    "Hide nights": "Hide nights",
    "Nights that need no hotel": "Nights that need no hotel",
    "Cancel": "Cancel",
    "A night train or a cruise without a cabin room type needs no hotel; a cruise with a cabin is better added as a hotel room type.": "A night train or a cruise without a cabin room type needs no hotel; a cruise with a cabin is better added as a hotel room type.",
    "Night {0} has no hotel": (...a: unknown[]) => `Night ${a[0]} has no hotel`,
    "Supplier {0} is not active": (...a: unknown[]) => `Supplier ${a[0]} is not active`,
    "The operating DMC {0} is not active": (...a: unknown[]) => `The operating DMC ${a[0]} is not active`,
    "Day {0}: the hotel moves with no transfer": (...a: unknown[]) => `Day ${a[0]}: the hotel moves with no transfer`,
  },
  {
    "Could not save": "Không lưu được",
    "Saved": "Đã lưu",
    "Why": "Lý do",
    "Why do these nights need no hotel?": "Vì sao các đêm này không cần khách sạn?",
    "{0} / at least {1} characters": (...a: unknown[]) => `${a[0]} / tối thiểu ${a[1]} ký tự`,
    "Save nights": "Lưu các đêm",
    "Can agencies buy it?": "Đại lý mua được không?",
    "Night {0}": (...a: unknown[]) => `Đêm ${a[0]}`,
    "Nights {0} to {1} have no hotel": (...a: unknown[]) => `Đêm ${a[0]} đến ${a[1]} chưa có khách sạn`,
    "No hotel needed: nights {0}": (...a: unknown[]) => `Không cần khách sạn: đêm ${a[0]}`,
    "No night is marked as needing no hotel": "Chưa đánh dấu đêm nào không cần khách sạn",
    "Mark nights that need no hotel": "Đánh dấu đêm không cần khách sạn",
    "Show nights": "Xem các đêm",
    "Hide nights": "Ẩn các đêm",
    "Nights that need no hotel": "Các đêm không cần khách sạn",
    "Cancel": "Huỷ",
    "A night train or a cruise without a cabin room type needs no hotel; a cruise with a cabin is better added as a hotel room type.": "Tàu đêm hoặc du thuyền không có loại phòng cabin thì không cần khách sạn; du thuyền có cabin nên được thêm như một loại phòng khách sạn.",
    "Night {0} has no hotel": (...a: unknown[]) => `Đêm ${a[0]} chưa có khách sạn`,
    "Supplier {0} is not active": (...a: unknown[]) => `Nhà cung cấp ${a[0]} chưa hoạt động`,
    "The operating DMC {0} is not active": (...a: unknown[]) => `DMC vận hành ${a[0]} chưa hoạt động`,
    "Day {0}: the hotel moves with no transfer": (...a: unknown[]) => `Ngày ${a[0]}: đổi khách sạn sang nơi khác mà không có xe đưa đón`,
  },
  ),
);
