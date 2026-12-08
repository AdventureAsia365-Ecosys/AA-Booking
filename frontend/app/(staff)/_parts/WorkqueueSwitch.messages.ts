// app/(staff)/_parts/WorkqueueSwitch.messages.ts
// AA-1389: the English and Vietnamese text of WorkqueueSwitch.tsx (kit core/i18n.ts). The keys are the English text.
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(
  defineMessages(
  {
    "Cross-app counts": "Cross-app counts",
    "Whether Booking tells the CIS and CRM Today pages how many items wait for a person here. Counts only: never names, money, ids or text. Turning it off applies at once; every change is in the audit log.": "Whether Booking tells the CIS and CRM Today pages how many items wait for a person here. Counts only: never names, money, ids or text. Turning it off applies at once; every change is in the audit log.",
    "Answer the CIS and CRM Today": "Answer the CIS and CRM Today",
    "Off: the other apps show Booking as unavailable, never as zero. Outside Dev it stays off until the audience-bound sign-in is live.": "Off: the other apps show Booking as unavailable, never as zero. Outside Dev it stays off until the audience-bound sign-in is live.",
    "Requests per person and minute": "Requests per person and minute",
    "Requests per calling app and minute": "Requests per calling app and minute",
    "Allowed {0} to {1}, per API task.": (...a: unknown[]) => `Allowed ${a[0]} to ${a[1]}, per API task.`,
    "Save limits": "Save limits",
    "Cross-app counts saved": "Cross-app counts saved",
    "Last changed": "Last changed",
    "Not set up yet: the database change for this setting is not applied.": "Not set up yet: the database change for this setting is not applied.",
  },
  {
    "Cross-app counts": "Số đếm liên ứng dụng",
    "Whether Booking tells the CIS and CRM Today pages how many items wait for a person here. Counts only: never names, money, ids or text. Turning it off applies at once; every change is in the audit log.": "Booking có báo cho trang Today của CIS và CRM biết bao nhiêu việc đang chờ một người ở đây hay không. Chỉ con số: không bao giờ tên, tiền, mã hay nội dung. Tắt có hiệu lực ngay; mọi thay đổi đều ghi vào nhật ký kiểm tra.",
    "Answer the CIS and CRM Today": "Trả lời Today của CIS và CRM",
    "Off: the other apps show Booking as unavailable, never as zero. Outside Dev it stays off until the audience-bound sign-in is live.": "Tắt: các ứng dụng khác hiện Booking là không có dữ liệu, không bao giờ là số không. Ngoài Dev nó vẫn tắt cho tới khi đăng nhập gắn đối tượng được bật.",
    "Requests per person and minute": "Số yêu cầu mỗi người mỗi phút",
    "Requests per calling app and minute": "Số yêu cầu mỗi ứng dụng gọi tới mỗi phút",
    "Allowed {0} to {1}, per API task.": (...a: unknown[]) => `Cho phép từ ${a[0]} đến ${a[1]}, cho mỗi task API.`,
    "Save limits": "Lưu giới hạn",
    "Cross-app counts saved": "Đã lưu số đếm liên ứng dụng",
    "Last changed": "Lần đổi gần nhất",
    "Not set up yet: the database change for this setting is not applied.": "Chưa thiết lập: thay đổi cơ sở dữ liệu cho cài đặt này chưa được áp dụng.",
  },
  ),
);
