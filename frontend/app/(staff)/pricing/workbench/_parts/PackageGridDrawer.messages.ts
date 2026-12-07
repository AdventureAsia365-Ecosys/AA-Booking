// app/(staff)/pricing/workbench/_parts/PackageGridDrawer.messages.ts
// AA-1379: the English and Vietnamese text of PackageGridDrawer.tsx (kit core/i18n.ts). The keys are the English text;
// the phrasebook registers the Vietnamese side.
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(defineMessages(
  {
    "DMC package prices": "DMC package prices",
    "Import as draft": "Import as draft",
    "One row per tour: the DMC's net price per person for the whole tour, by group size, with the single supplement and the child price. Pick the DMC, download its grid (its tours are listed already), fill the tours it sells, then Check and Import. A second person publishes the draft contract; the publish switches the packages on and the tours price from them at once.":
      "One row per tour: the DMC's net price per person for the whole tour, by group size, with the single supplement and the child price. Pick the DMC, download its grid (its tours are listed already), fill the tours it sells, then Check and Import. A second person publishes the draft contract; the publish switches the packages on and the tours price from them at once.",
    "DMC": "DMC",
    "Pick a DMC": "Pick a DMC",
    "Loading the DMCs…": "Loading the DMCs…",
    "No active DMC yet. Activate one under Suppliers first.": "No active DMC yet. Activate one under Suppliers first.",
    "Showing the first {0} DMCs.": (...a: unknown[]) => `Showing the first ${a[0]} DMCs.`,
    "The DMCs could not be loaded.": "The DMCs could not be loaded.",
    "Download the DMC's package grid": "Download the DMC's package grid",
    "The package grid could not be downloaded.": "The package grid could not be downloaded.",
    "Filled package grid (.xlsx)": "Filled package grid (.xlsx)",
    "Check the grid": "Check the grid",
    "Pick the DMC first.": "Pick the DMC first.",
    "Pick the filled package grid first.": "Pick the filled package grid first.",
    "A package grid is at most 2 MB.": "A package grid is at most 2 MB.",
    "The file could not be read.": "The file could not be read.",
    "Problems in the grid": "Problems in the grid",
    " row {0}": (...a: unknown[]) => ` row ${a[0]}`,
    "{0} problem(s) in the grid: nothing was imported.": (...a: unknown[]) =>
      `${a[0]} problem(s) in the grid: nothing was imported.`,
    "{0} · {1} · {2} prices for {3} tour(s)": (...a: unknown[]) => `${a[0]} · ${a[1]} · ${a[2]} prices for ${a[3]} tour(s)`,
    "Importing replaces the draft of the same title and start date (nothing is duplicated).":
      "Importing replaces the draft of the same title and start date (nothing is duplicated).",
    "Draft contract saved with {0} prices. A second person publishes it under Suppliers.": (...a: unknown[]) =>
      `Draft contract saved with ${a[0]} prices. A second person publishes it under Suppliers.`,
    "Open the DMC": "Open the DMC",
  },
  {
    "DMC package prices": "Giá gói của DMC",
    "Import as draft": "Nhập thành bản nháp",
    "One row per tour: the DMC's net price per person for the whole tour, by group size, with the single supplement and the child price. Pick the DMC, download its grid (its tours are listed already), fill the tours it sells, then Check and Import. A second person publishes the draft contract; the publish switches the packages on and the tours price from them at once.":
      "Mỗi tour một dòng: giá net mỗi khách của DMC cho trọn tour, theo số khách, kèm phụ thu phòng đơn và giá trẻ em. Chọn DMC, tải bảng của DMC đó (đã có sẵn các tour), điền các tour DMC bán, rồi Kiểm tra và Nhập. Người thứ hai công bố hợp đồng nháp; khi công bố, các gói được bật và tour có giá ngay từ gói.",
    "DMC": "DMC",
    "Pick a DMC": "Chọn một DMC",
    "Loading the DMCs…": "Đang tải danh sách DMC…",
    "No active DMC yet. Activate one under Suppliers first.": "Chưa có DMC nào đang hoạt động. Hãy kích hoạt một DMC ở mục Nhà cung cấp trước.",
    "Showing the first {0} DMCs.": (...a: unknown[]) => `Đang hiện ${a[0]} DMC đầu tiên.`,
    "The DMCs could not be loaded.": "Không tải được danh sách DMC.",
    "Download the DMC's package grid": "Tải bảng giá gói của DMC",
    "The package grid could not be downloaded.": "Không tải được bảng giá gói.",
    "Filled package grid (.xlsx)": "Bảng giá gói đã điền (.xlsx)",
    "Check the grid": "Kiểm tra bảng",
    "Pick the DMC first.": "Hãy chọn DMC trước.",
    "Pick the filled package grid first.": "Hãy chọn bảng giá gói đã điền trước.",
    "A package grid is at most 2 MB.": "Bảng giá gói tối đa 2 MB.",
    "The file could not be read.": "Không đọc được tệp.",
    "Problems in the grid": "Lỗi trong bảng",
    " row {0}": (...a: unknown[]) => ` dòng ${a[0]}`,
    "{0} problem(s) in the grid: nothing was imported.": (...a: unknown[]) => `${a[0]} lỗi trong bảng: chưa nhập gì.`,
    "{0} · {1} · {2} prices for {3} tour(s)": (...a: unknown[]) => `${a[0]} · ${a[1]} · ${a[2]} giá cho ${a[3]} tour`,
    "Importing replaces the draft of the same title and start date (nothing is duplicated).":
      "Khi nhập, bản nháp cùng tiêu đề và ngày bắt đầu được thay thế (không tạo trùng).",
    "Draft contract saved with {0} prices. A second person publishes it under Suppliers.": (...a: unknown[]) =>
      `Đã lưu hợp đồng nháp với ${a[0]} giá. Người thứ hai công bố ở mục Nhà cung cấp.`,
    "Open the DMC": "Mở DMC",
  },
));
