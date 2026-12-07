// app/(staff)/pricing/workbench/_parts/PackagePriceDrawer.messages.ts
// AA-1381: the English and Vietnamese text of PackagePriceDrawer.tsx (kit core/i18n.ts). The keys are the English text;
// the phrasebook registers the Vietnamese side.
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

type A = unknown[];

export const MSG = phrasebook(defineMessages(
  {
    "Package price": "Package price",
    "DMC package price": "DMC package price",
    "Save draft": "Save draft",
    "The DMC's net price per person for this whole tour, by group size, sharing a twin room, with the single supplement and the child price. Saving puts it in the DMC's draft of package prices; a second person publishes that draft under Suppliers and the tour prices from it at once.":
      "The DMC's net price per person for this whole tour, by group size, sharing a twin room, with the single supplement and the child price. Saving puts it in the DMC's draft of package prices; a second person publishes that draft under Suppliers and the tour prices from it at once.",
    "DMC": "DMC",
    "Pick a DMC": "Pick a DMC",
    "Loading the DMCs…": "Loading the DMCs…",
    "The DMCs could not be loaded.": "The DMCs could not be loaded.",
    "No DMC yet. Use Quick add DMC first.": "No DMC yet. Use Quick add DMC first.",
    " (waiting for activation)": " (waiting for activation)",
    "Loading the tour's prices…": "Loading the tour's prices…",
    "Saves into the draft “{0}” ({1}) that waits for a second person.": (...a: A) =>
      `Saves into the draft “${a[0]}” (${a[1]}) that waits for a second person.`,
    "Creates the draft “{0}” from {1}.": (...a: A) => `Creates the draft “${a[0]}” from ${a[1]}.`,
    "Prefilled from the DMC's draft.": "Prefilled from the DMC's draft.",
    "Prefilled from the price in force.": "Prefilled from the price in force.",
    "This tour has {0} date ranges in that contract; saving keeps only the one shown.": (...a: A) =>
      `This tour has ${a[0]} date ranges in that contract; saving keeps only the one shown.`,
    "The DMC is waiting for activation: a second person activates it, then publishes the draft.":
      "The DMC is waiting for activation: a second person activates it, then publishes the draft.",
    "Currency": "Currency",
    "Every price of the draft is in this currency.": "Every price of the draft is in this currency.",
    "Net per person by group size": "Net per person by group size",
    "Fill at least one group size; an empty cell is not priced.": "Fill at least one group size; an empty cell is not priced.",
    "{0} traveller": (...a: A) => `${a[0]} traveller`,
    "{0} travellers": (...a: A) => `${a[0]} travellers`,
    "{0}-{1} travellers": (...a: A) => `${a[0]}-${a[1]} travellers`,
    "{0}+ travellers": (...a: A) => `${a[0]}+ travellers`,
    "Single supplement": "Single supplement",
    "Extra per traveller in a single room.": "Extra per traveller in a single room.",
    "Child net": "Child net",
    "Child age min": "Child age min",
    "Child age max": "Child age max",
    "Valid from": "Valid from",
    "Valid to": "Valid to",
    "Empty = the draft's dates.": "Empty = the draft's dates.",
    "Notes": "Notes",
    "{0} problem(s): nothing was saved.": (...a: A) => `${a[0]} problem(s): nothing was saved.`,
    "Saved {0} prices in the draft “{1}”. A second person publishes it under Suppliers.": (...a: A) =>
      `Saved ${a[0]} prices in the draft “${a[1]}”. A second person publishes it under Suppliers.`,
    "Open the DMC": "Open the DMC",
  },
  {
    "Package price": "Giá gói",
    "DMC package price": "Giá gói của DMC",
    "Save draft": "Lưu bản nháp",
    "The DMC's net price per person for this whole tour, by group size, sharing a twin room, with the single supplement and the child price. Saving puts it in the DMC's draft of package prices; a second person publishes that draft under Suppliers and the tour prices from it at once.":
      "Giá net mỗi khách của DMC cho trọn tour này, theo số khách, ở phòng đôi, kèm phụ thu phòng đơn và giá trẻ em. Khi lưu, giá vào bản nháp giá gói của DMC; người thứ hai công bố bản nháp đó ở mục Nhà cung cấp và tour có giá ngay.",
    "DMC": "DMC",
    "Pick a DMC": "Chọn một DMC",
    "Loading the DMCs…": "Đang tải danh sách DMC…",
    "The DMCs could not be loaded.": "Không tải được danh sách DMC.",
    "No DMC yet. Use Quick add DMC first.": "Chưa có DMC nào. Hãy dùng Thêm nhanh DMC trước.",
    " (waiting for activation)": " (chờ kích hoạt)",
    "Loading the tour's prices…": "Đang tải giá của tour…",
    "Saves into the draft “{0}” ({1}) that waits for a second person.": (...a: A) =>
      `Lưu vào bản nháp “${a[0]}” (${a[1]}) đang chờ người thứ hai.`,
    "Creates the draft “{0}” from {1}.": (...a: A) => `Tạo bản nháp “${a[0]}” từ ${a[1]}.`,
    "Prefilled from the DMC's draft.": "Đã điền sẵn từ bản nháp của DMC.",
    "Prefilled from the price in force.": "Đã điền sẵn từ giá đang áp dụng.",
    "This tour has {0} date ranges in that contract; saving keeps only the one shown.": (...a: A) =>
      `Tour này có ${a[0]} khoảng ngày trong hợp đồng đó; khi lưu chỉ giữ khoảng đang hiện.`,
    "The DMC is waiting for activation: a second person activates it, then publishes the draft.":
      "DMC đang chờ kích hoạt: người thứ hai kích hoạt DMC rồi công bố bản nháp.",
    "Currency": "Tiền tệ",
    "Every price of the draft is in this currency.": "Mọi giá của bản nháp dùng tiền tệ này.",
    "Net per person by group size": "Giá net mỗi khách theo số khách",
    "Fill at least one group size; an empty cell is not priced.": "Điền ít nhất một mức số khách; ô để trống là không có giá.",
    "{0} traveller": (...a: A) => `${a[0]} khách`,
    "{0} travellers": (...a: A) => `${a[0]} khách`,
    "{0}-{1} travellers": (...a: A) => `${a[0]}-${a[1]} khách`,
    "{0}+ travellers": (...a: A) => `${a[0]}+ khách`,
    "Single supplement": "Phụ thu phòng đơn",
    "Extra per traveller in a single room.": "Phần thêm mỗi khách khi ở phòng đơn.",
    "Child net": "Giá net trẻ em",
    "Child age min": "Tuổi trẻ em từ",
    "Child age max": "Tuổi trẻ em đến",
    "Valid from": "Hiệu lực từ",
    "Valid to": "Hiệu lực đến",
    "Empty = the draft's dates.": "Để trống = theo ngày của bản nháp.",
    "Notes": "Ghi chú",
    "{0} problem(s): nothing was saved.": (...a: A) => `${a[0]} lỗi: chưa lưu gì.`,
    "Saved {0} prices in the draft “{1}”. A second person publishes it under Suppliers.": (...a: A) =>
      `Đã lưu ${a[0]} giá vào bản nháp “${a[1]}”. Người thứ hai công bố ở mục Nhà cung cấp.`,
    "Open the DMC": "Mở DMC",
  },
));
