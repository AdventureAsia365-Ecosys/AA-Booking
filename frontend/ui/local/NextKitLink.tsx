// ui/local/NextKitLink.tsx — next/link as the kit's link: ui/local/AdminShell.tsx gives it to KitLinkProvider, so every
// kit link (PageHeader `back`, KitLink, NeedsYouNow rows, link tabs) opens the page without a full reload.
import Link from "next/link";
import type { KitLinkProps } from "../core/KitLink";

export function NextKitLink({ href, children, ...rest }: KitLinkProps) {
  return (
    <Link href={href} {...rest}>
      {children}
    </Link>
  );
}
