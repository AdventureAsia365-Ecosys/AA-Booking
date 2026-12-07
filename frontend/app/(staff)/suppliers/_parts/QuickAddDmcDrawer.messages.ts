// app/(staff)/suppliers/_parts/QuickAddDmcDrawer.messages.ts
// AA-1381: the English and Vietnamese text of QuickAddDmcDrawer.tsx (kit core/i18n.ts). The keys are the English text.
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

type A = unknown[];

export const MSG = phrasebook(defineMessages(
  {
    "Quick add DMC": "Quick add DMC",
    "Add DMC": "Add DMC",
    "Five fields for a new DMC. It is created waiting for activation (a second person activates it), with a draft of package prices in its currency and payment terms, ready for the tours' package prices.":
      "Five fields for a new DMC. It is created waiting for activation (a second person activates it), with a draft of package prices in its currency and payment terms, ready for the tours' package prices.",
    "Company name": "Company name",
    "Country": "Country",
    "Pick a country": "Pick a country",
    "Contact e-mail": "Contact e-mail",
    "Currency": "Currency",
    "The currency of the DMC's prices.": "The currency of the DMC's prices.",
    "Payment terms": "Payment terms",
    "Pick the payment terms": "Pick the payment terms",
    "Deposit %": "Deposit %",
    "Due days": "Due days",
    "Days before the service (prepayment, deposit) or after it (after service, statement).":
      "Days before the service (prepayment, deposit) or after it (after service, statement).",
    "Fill the five fields.": "Fill the five fields.",
    "DMC {0} added, waiting for activation, with its draft “{1}”.": (...a: A) =>
      `DMC ${a[0]} added, waiting for activation, with its draft “${a[1]}”.`,
  },
  {
    "Quick add DMC": "Thêm nhanh DMC",
    "Add DMC": "Thêm DMC",
    "Five fields for a new DMC. It is created waiting for activation (a second person activates it), with a draft of package prices in its currency and payment terms, ready for the tours' package prices.":
      "Năm trường cho một DMC mới. DMC được tạo ở trạng thái chờ kích hoạt (người thứ hai kích hoạt), kèm bản nháp giá gói theo tiền tệ và điều khoản thanh toán của DMC, sẵn sàng nhập giá gói cho các tour.",
    "Company name": "Tên công ty",
    "Country": "Quốc gia",
    "Pick a country": "Chọn quốc gia",
    "Contact e-mail": "E-mail liên hệ",
    "Currency": "Tiền tệ",
    "The currency of the DMC's prices.": "Tiền tệ của giá DMC.",
    "Payment terms": "Điều khoản thanh toán",
    "Pick the payment terms": "Chọn điều khoản thanh toán",
    "Deposit %": "Đặt cọc %",
    "Due days": "Số ngày đến hạn",
    "Days before the service (prepayment, deposit) or after it (after service, statement).":
      "Số ngày trước dịch vụ (trả trước, đặt cọc) hoặc sau dịch vụ (sau dịch vụ, bảng kê).",
    "Fill the five fields.": "Hãy điền đủ năm trường.",
    "DMC {0} added, waiting for activation, with its draft “{1}”.": (...a: A) =>
      `Đã thêm DMC ${a[0]}, chờ kích hoạt, kèm bản nháp “${a[1]}”.`,
  },
));
