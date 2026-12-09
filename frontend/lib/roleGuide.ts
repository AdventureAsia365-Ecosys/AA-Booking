// lib/roleGuide.ts
// AA-1392 — the "Your job here" link of the Booking Today page (/today): the role guide of the root docs
// (docs/guides/roles-who-does-what.md, its Vietnamese copy roles-who-does-what.vi.md), opened in the CIS docs reader
// (CIS admin /admin/docs, the same staff sign-in) at the section of the signed-in person's role. Pure (type imports
// only), tested in lib/roleGuide.test.mjs.
//
// The section follows what the person may do, never a role name (lib/rbacNoRoleNameGates.test.mjs; a custom role
// holds capabilities, not a built-in name): the business owner first (GET /booking/today/owner names her as the
// viewer, from her CIS marker), then an administrator (staff.admin: the tech lead), then B2B booking care
// (trip_case.write: Sales, the Booking half of the content + B2B desk preset), else the guide's table of the roles
// nobody holds today (Product & operations, Finance, Content creator).
//
// The anchors are the CIS reader's heading slugs (AA-CIS-App lib/docsReader.ts slugify, prefixed "doc-"); CIS keeps
// the same table in its lib/roleGuide.ts and checks it against slugify there. A Vietnamese UI opens the .vi.md copy
// (ROLE_GUIDE_VI in lib/roleGuide.vi.ts, picked with useLocalized) at its own Vietnamese heading: the reader shows a
// translation link through its original with that language chosen and keeps the address hash.

export type RoleGuideSection = "tech_lead" | "business_owner" | "content_b2b" | "other";

export interface RoleGuideDoc {
  /** The page in the docs bundle (repo-relative path, as the reader's ?path= takes it). */
  path: string;
  /** The heading of each section, as the page writes it. */
  headings: Record<RoleGuideSection, string>;
  /** The reader's slug of each heading (lower case, punctuation dropped, each space a "-"). */
  anchors: Record<RoleGuideSection, string>;
}

/** The English guide. */
export const ROLE_GUIDE: RoleGuideDoc = {
  path: "docs/guides/roles-who-does-what.md",
  headings: {
    tech_lead: "Tech lead (admin)",
    business_owner: "Business owner",
    content_b2b: "Content + B2B staff member",
    other: "Other roles in the code (unused today)",
  },
  anchors: {
    tech_lead: "tech-lead-admin",
    business_owner: "business-owner",
    content_b2b: "content--b2b-staff-member",
    other: "other-roles-in-the-code-unused-today",
  },
};

/** The capabilities (GET /booking/staff/me `permissions`) that pick a section. */
export const ROLE_GUIDE_ADMIN_PERMISSION = "staff.admin";
export const ROLE_GUIDE_B2B_PERMISSION = "trip_case.write";

/** The guide section of the signed-in person: the owner read's viewer, then the capabilities. */
export function roleGuideSection(businessOwner: boolean, permissions: readonly string[]): RoleGuideSection {
  if (businessOwner) return "business_owner";
  if (permissions.includes(ROLE_GUIDE_ADMIN_PERMISSION)) return "tech_lead";
  if (permissions.includes(ROLE_GUIDE_B2B_PERMISSION)) return "content_b2b";
  return "other";
}

/** The CIS docs reader address of the guide (English or Vietnamese) at that section. `cisAdminUrl` has no trailing
 *  slash (lib/config.ts CIS_ADMIN_URL). */
export function roleGuideHref(cisAdminUrl: string, doc: RoleGuideDoc, section: RoleGuideSection): string {
  return `${cisAdminUrl}/admin/docs?path=${encodeURIComponent(doc.path)}#doc-${encodeURIComponent(doc.anchors[section])}`;
}
