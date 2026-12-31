// app/(staff)/today/_parts/CisLink.tsx
// AA-1390 — the link component of the Today list: a CIS row opens the CIS admin in a new tab, like every other link to
// CIS (ManagedInCisLink); a Booking row stays a client-side navigation.

import { CIS_ADMIN_URL } from "@/lib/config";
import type { KitLinkProps } from "@/ui/core/KitLink";
import { NextKitLink } from "@/ui/local/NextKitLink";

export function CisLink({ href, children, ...rest }: KitLinkProps) {
  if (!href.startsWith(`${CIS_ADMIN_URL}/`)) {
    return (
      <NextKitLink href={href} {...rest}>
        {children}
      </NextKitLink>
    );
  }
  return (
    <a href={href} {...rest} target="_blank" rel="noopener noreferrer">
      {children}
    </a>
  );
}
