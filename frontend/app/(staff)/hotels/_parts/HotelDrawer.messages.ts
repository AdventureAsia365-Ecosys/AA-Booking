// app/(staff)/hotels/_parts/HotelDrawer.messages.ts
// AA-1325: the English and Vietnamese text of HotelDrawer.tsx, the hotel quick look (kit core/i18n.ts). The keys are
// the English text.
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
  {
    "Hotel": "Hotel",
    "Loading hotel": "Loading hotel",
    "Could not load the hotel.": "Could not load the hotel.",
    "via": "via",
    "Edit": "Edit",
    "Open hotel page": "Open hotel page",
    "City / place": "City / place",
    "Style": "Style",
    "Check-in / check-out": "Check-in / check-out",
    "Room types": "Room types",
    "Rates in force": "Rates in force",
    "Suppliers": "Suppliers",
    "Facts, rooms, suppliers, rates and activity are on the hotel page.": "Facts, rooms, suppliers, rates and activity are on the hotel page.",
  },
  {
    "Hotel": "Khách sạn",
    "Loading hotel": "Đang tải khách sạn",
    "Could not load the hotel.": "Không tải được khách sạn.",
    "via": "qua",
    "Edit": "Sửa",
    "Open hotel page": "Mở trang khách sạn",
    "City / place": "Thành phố / địa điểm",
    "Style": "Phong cách",
    "Check-in / check-out": "Nhận phòng / trả phòng",
    "Room types": "Loại phòng",
    "Rates in force": "Giá đang áp dụng",
    "Suppliers": "Nhà cung cấp",
    "Facts, rooms, suppliers, rates and activity are on the hotel page.": "Thông tin, phòng, nhà cung cấp, giá và hoạt động nằm trên trang khách sạn.",
  },
  ),
);
