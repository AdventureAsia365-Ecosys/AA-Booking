"use client";
// ui/local/StaffCard.tsx
// The signed-in person above Collapse (the kit AppShell's `sidebarFoot` slot): initials, name, Booking role, sign out.
// The icon rail keeps the initials only (data-kit-nav="label" hides the rest).

import { useRouter } from "next/navigation";
import { LogOut } from "lucide-react";
import { IconButton } from "../core/Buttons";
import { K, SPACE, TYPE, alpha } from "../core/tokens";
import { useT } from "../core/useI18n";
import { MSG } from "./shell.messages";
import { signOut } from "./signOut";
import { staffDisplay, useStaff } from "./StaffContext";
import { useTx } from "./useTx";

export function StaffCard() {
  const t = useT(MSG);
  const tx = useTx();
  const router = useRouter();
  const { name, initials, roleLabel } = staffDisplay(useStaff());
  const role = tx(roleLabel);
  return (
    <div data-testid="sidebar-staff" style={{ borderTop: `1px solid ${alpha(K.sideText, 10)}`, paddingTop: SPACE.sm }}>
      <div data-kit-nav="row">
        <span aria-hidden="true" title={`${name} (${role})`} style={AVATAR_STYLE}>{initials}</span>
        <span data-kit-nav="label" style={{ flex: 1, minWidth: 0 }}>
          <span style={{ ...ONE_LINE, fontSize: TYPE.small, fontWeight: 600, color: K.sideTitle }}>{name}</span>
          <span style={{ ...ONE_LINE, fontSize: TYPE.caption, color: K.sideText2 }}>{role}</span>
        </span>
        <span data-kit-nav="label">
          <IconButton variant="plain" label={t("Sign out")} onClick={() => void signOut(router)} style={{ color: K.sideText2 }}>
            <LogOut size={14} />
          </IconButton>
        </span>
      </div>
    </div>
  );
}

const ONE_LINE: React.CSSProperties = { display: "block", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" };
// sideTitle, not the accent: the accent on its own tint was 4.04:1 in the light theme.
const AVATAR_STYLE: React.CSSProperties = {
  width: 32, height: 32, borderRadius: "50%", flexShrink: 0, display: "grid", placeItems: "center",
  background: alpha(K.accent, 22), color: K.sideTitle, fontSize: TYPE.caption, fontWeight: 700,
};
