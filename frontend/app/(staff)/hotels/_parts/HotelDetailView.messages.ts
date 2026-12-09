// app/(staff)/hotels/_parts/HotelDetailView.messages.ts
// AA-1325: the English and Vietnamese text of HotelDetailView.tsx (kit core/i18n.ts). The keys are the English text.
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
  {
    "Hotels": "Hotels",
    "Overview": "Overview",
    "Rooms": "Rooms",
    "Suppliers": "Suppliers",
    "Rates": "Rates",
    "Loading hotel": "Loading hotel",
    "Hotel not found": "Hotel not found",
    "The link may be wrong, or the code was mistyped.": "The link may be wrong, or the code was mistyped.",
    "Back to hotels": "Back to hotels",
    "You do not have access to hotels": "You do not have access to hotels",
    "Your Booking role cannot read supply records.": "Your Booking role cannot read supply records.",
    "Could not load the hotel.": "Could not load the hotel.",
    "Edit hotel": "Edit hotel",
    "Added on": "Added on",
    "First listed by": "First listed by",
    "This hotel is inactive: it stays on record, but proposals cannot newly book its rooms.": "This hotel is inactive: it stays on record, but proposals cannot newly book its rooms.",
  },
  {
    "Hotels": "Khách sạn",
    "Overview": "Tổng quan",
    "Rooms": "Phòng",
    "Suppliers": "Nhà cung cấp",
    "Rates": "Giá",
    "Loading hotel": "Đang tải khách sạn",
    "Hotel not found": "Không tìm thấy khách sạn",
    "The link may be wrong, or the code was mistyped.": "Có thể liên kết sai, hoặc mã bị gõ nhầm.",
    "Back to hotels": "Quay lại danh sách khách sạn",
    "You do not have access to hotels": "Bạn không có quyền xem khách sạn",
    "Your Booking role cannot read supply records.": "Vai trò Booking của bạn không đọc được dữ liệu nguồn cung.",
    "Could not load the hotel.": "Không tải được khách sạn.",
    "Edit hotel": "Sửa khách sạn",
    "Added on": "Thêm ngày",
    "First listed by": "Nhà cung cấp đầu tiên",
    "This hotel is inactive: it stays on record, but proposals cannot newly book its rooms.": "Khách sạn này đang ngưng hoạt động: vẫn được lưu, nhưng đề xuất không thể đặt mới phòng của nó.",
  },
  ),
);
