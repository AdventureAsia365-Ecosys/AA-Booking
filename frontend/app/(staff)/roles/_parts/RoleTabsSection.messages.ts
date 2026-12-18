// app/(staff)/roles/_parts/RoleTabsSection.messages.ts
// AA-1432: the English and Vietnamese text of RoleTabsSection.tsx (kit core/i18n.ts). The keys are the English text.
import { defineMessages } from "@/ui/core/i18n";
import { phrasebook } from "@/ui/local/phrasebook";

export const MSG = phrasebook(defineMessages(
  {
    "Tabs per role": "Tabs per role",
    "Each person holds one standard role and sees only the tabs ticked for it; other tabs are not shown and their links are refused. Admin sees every tab. Locked boxes are pages the role's permissions do not open.":
      "Each person holds one standard role and sees only the tabs ticked for it; other tabs are not shown and their links are refused. Admin sees every tab. Locked boxes are pages the role's permissions do not open.",
    "Undo changes": "Undo changes",
    "Save tabs": "Save tabs",
    "{0}: {1} tabs": (...a: unknown[]) => `${a[0]}: ${a[1]} tabs`,
    "Default tabs (not saved yet)": "Default tabs (not saved yet)",
    "Not in this role's permissions": "Not in this role's permissions",
    "Tab": "Tab",
    "Always": "Always",
    "Tabs saved. People see them on their next page load.": "Tabs saved. People see them on their next page load.",
    "Tabs cannot be saved yet: the setting is not installed.": "Tabs cannot be saved yet: the setting is not installed.",
    "Something went wrong": "Something went wrong",
  },
  {
    "Tabs per role": "Tab theo vai trò",
    "Each person holds one standard role and sees only the tabs ticked for it; other tabs are not shown and their links are refused. Admin sees every tab. Locked boxes are pages the role's permissions do not open.":
      "Mỗi người giữ một vai trò chuẩn và chỉ thấy các tab được tích cho vai trò đó; tab khác không hiện và đường dẫn tới chúng bị từ chối. Admin thấy mọi tab. Ô bị khoá là trang mà quyền của vai trò không mở được.",
    "Undo changes": "Bỏ thay đổi",
    "Save tabs": "Lưu tab",
    "{0}: {1} tabs": (...a: unknown[]) => `${a[0]}: ${a[1]} tab`,
    "Default tabs (not saved yet)": "Tab mặc định (chưa lưu)",
    "Not in this role's permissions": "Không thuộc quyền của vai trò này",
    "Tab": "Tab",
    "Always": "Luôn có",
    "Tabs saved. People see them on their next page load.": "Đã lưu tab. Mọi người thấy thay đổi ở lần tải trang tiếp theo.",
    "Tabs cannot be saved yet: the setting is not installed.": "Chưa lưu được tab: thiết lập chưa được cài.",
    "Something went wrong": "Đã có lỗi",
  },
));
