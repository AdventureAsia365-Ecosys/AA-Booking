// lib/supplierTabs.ts — AA-1393: which money tabs of the supplier detail page a caller sees. The API refuses the rest
// with 403, so the page never offers a tab that can only fail:
// - Bills (supplier bills and payouts): bill.read;
// - Bank accounts (even the masked list): bill.read or a supplier bank capability
//   (backend app/suppliers/bank_accounts.py LIST_NEEDS_ANY). The "B2B desk" custom role (Sales without bill.read)
//   sees neither.

export const BANK_LIST_NEEDS_ANY = ["bill.read", "supplier_bank.read", "supplier_bank.write", "supplier_bank.approve"] as const;

/** May a caller holding `permissions` see the supplier tab `key`? Tabs other than bills and bank are always shown. */
export function supplierTabAllowed(key: string, permissions: readonly string[]): boolean {
  if (key === "bills") return permissions.includes("bill.read");
  if (key === "bank") return BANK_LIST_NEEDS_ANY.some((p) => permissions.includes(p));
  return true;
}
