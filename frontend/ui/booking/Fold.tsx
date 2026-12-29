"use client";
// ui/booking/Fold.tsx
// AA-1320 — a part of a page that starts closed: one button with the label (the caller writes the count into it) and,
// open, the content under it. The content is not in the page while closed. A caller that needs it open from the start
// passes `startOpen`; to go back to that start (another search, another record), change its `key`.

import { useId, useState, type ReactNode } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import { LinkButton } from "../core/Buttons";

export function Fold({ label, startOpen = false, inset = false, testId, children }: {
  label: ReactNode;
  startOpen?: boolean;
  /** Inside a card without padding: the button lines up with rows padded 20 px. */
  inset?: boolean;
  testId?: string;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(startOpen);
  const id = useId();
  const Icon = open ? ChevronDown : ChevronRight;
  return (
    <div data-testid={testId}>
      <div className={inset ? "px-5" : undefined}>
        <LinkButton tone="muted" className="min-h-11" aria-expanded={open} aria-controls={open ? id : undefined} onClick={() => setOpen((o) => !o)}>
          <Icon size={14} aria-hidden /> {label}
        </LinkButton>
      </div>
      {open && <div id={id}>{children}</div>}
    </div>
  );
}
