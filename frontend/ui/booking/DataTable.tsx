"use client";
// ui/booking/DataTable.tsx
// AA-996 — the Booking list table: the kit DataTable (ui/core/DataTable.tsx, the kit core copy, never edited here)
// plus a compact density for zoomed laptops. Every page imports `DataTable` from "@/ui", which is this wrapper, so the
// density applies to every list without a per-page change.
//
// Compact density = a window from 768 px (below that the kit draws phone cards) to 1199 px CSS wide, e.g. a 1440 px
// laptop at 125-150 % browser zoom (Nghiệp's real setup: 150 % ≈ 960 px). At 1200 px and wider nothing changes.
//   - Smaller cell paddings (app/globals.css `.bk-dt`, pure CSS, so nothing shifts after hydration); the shell turns
//     the sidebar into its icon rail and narrows the page gutter in the same window (also CSS).
//   - Columns marked `meta: { compact: "drawer" }` (FX amounts, audit facts such as "Updated" / "Recorded by",
//     secondary counts) leave the table and show in the row's details drawer, opened by a details button in a narrow
//     column placed before the row menu / open column (or last). Every value stays one click away.
//   - The page's `tableMinWidth` (sized for 1400-1440 px) is replaced by `compactMinWidth` (default none: the table
//     takes its frame and its columns share it).
//   - The CSV export does not depend on the density (review fix): the wrapper's CSV button exports every data column of
//     the page (the kit's header / accessor rule) over the rows the page passes, so a file exported at 960 px equals
//     the one exported at 1440 px. The Columns menu lists the columns the table shows (the folded ones are in the
//     drawer).
//
// AA-996 (audit slice 1, deviation 10): `filters` puts the page's FilterBar into the table toolbar. The wrapper and the
// bar's root are `display: contents` there (app/globals.css), so the search box shares the toolbar line with the kit's
// Columns / CSV buttons and the bar's filter row (`order: 2`, full width) sits right under them: one fixed shape on
// every list (Figma USER MANAGEMENT), instead of tools floating on a row of their own under a wrapping filter bar.
//
// AA-996 (review fix): every Booking CSV goes through the wrapper's button, at every density. The file = every column
// of the page (or the page's `csv` columns) except the row tools (selection, details button, row menu / open link,
// which carry no data), over the rows the page passes (all Booking lists filter in the page: `searchable={false}`),
// and every value passes the spreadsheet formula guard (csvCell.ts). The kit's own exporter is not used, because it
// writes the row-menu column and does not neutralise formulas, and ui/core/DataTable.tsx is the kit core copy, not edited here.

import { flexRender, getCoreRowModel, useReactTable, type ColumnDef, type RowData } from "@tanstack/react-table";
import { Download, PanelRightOpen } from "lucide-react";
import { useMemo, useState } from "react";
import { downloadCsv, toCsv } from "../core/csv";
import { safeCsvColumns } from "./csvCell";
import { DataTable as KitDataTable, type DataTableProps } from "../core/DataTable";
import { Drawer } from "../core/Drawer";
import { K, RADIUS, sans, TYPE } from "../core/tokens";
import { useMediaQuery } from "../core/useMediaQuery";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./DataTable.messages";

declare module "@tanstack/react-table" {
  // TanStack's documented way to type column meta (module augmentation); both type parameters are required by it.
  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  interface ColumnMeta<TData extends RowData, TValue> {
    /** Compact density (768-1199 px): this column leaves the table and shows in the row's details drawer. */
    compact?: "drawer";
    /** Phone card mode (< 768 px): the cell takes the card's full width without its label (kit core DataTable). */
    hideLabelOnCard?: boolean;
  }
}

/** The compact density window (keep in step with the `.bk-dt` / shell rules in app/globals.css). */
export const COMPACT_QUERY = "(min-width: 768px) and (max-width: 1199.98px)";

/** True in the compact density window (768-1199 px CSS wide). */
export function useIsCompact(): boolean {
  return useMediaQuery(COMPACT_QUERY);
}

/** Trailing columns that stay last (the row menu / open arrow): the details button goes before them. */
const TRAILING_IDS = new Set(["actions", "open", "menu"]);
const DETAILS_ID = "__details";

export type BookingDataTableProps<T> = DataTableProps<T> & {
  /** Minimum table width in compact density (default: none, the table fits its frame). */
  compactMinWidth?: number;
  /** The page's FilterBar: drawn in the toolbar row, before the Columns / CSV tools. */
  filters?: React.ReactNode;
  /** The CSV file's columns when they differ from the table's (a cell that shows two facts, e.g. a trip case with its
   *  customer underneath, still exports them as two columns). Default: one CSV column per table column. */
  csv?: CsvColumn<T>[];
};

export type CsvColumn<T> = { header: string; value: (row: T) => unknown };

export function DataTable<T>({ columns: pageColumns, tableMinWidth, compactMinWidth, filters, csv, ...rest }: BookingDataTableProps<T>) {
  // AA-1128 (B5): a plain-text column header kept in a module-level table (in English) is shown in the UI language
  // (the phrasebook, ui/local/phrasebook.ts); headers a page already translated, and render-function headers, pass as
  // they are. The CSV file uses the same headers.
  const tx = useTx();
  const columns = useMemo(
    () => pageColumns.map((c) => (typeof c.header === "string" && c.header ? { ...c, header: tx(c.header) } : c)),
    [pageColumns, tx],
  );
  const compact = useIsCompact();
  const { data, getRowId, enableCsv = false, csvFilename = "export" } = rest;
  const toolbarExtra = filters ? (
    <>
      <div className="bk-dt-filters" style={{ display: "contents" }}>
        {filters}
      </div>
      {rest.toolbarExtra}
    </>
  ) : (
    rest.toolbarExtra
  );
  // The open drawer's row, by id: resolved from the current `data` at render, so a refetch or a mutation shows fresh
  // values, and a row that left the data (page, filter, delete) closes the drawer.
  const [detailsId, setDetailsId] = useState<string | null>(null);
  // Leaving the compact window closes the drawer for good (otherwise it would reopen unasked when the window narrows
  // or the zoom comes back). Render-time state adjustment, React's documented alternative to an effect.
  if (!compact && detailsId !== null) setDetailsId(null);
  const folded = useMemo(() => columns.filter((c) => c.meta?.compact === "drawer"), [columns]);
  const folding = compact && folded.length > 0;
  const shown = useMemo(() => {
    if (!folding) return columns;
    const kept = columns.filter((c) => c.meta?.compact !== "drawer");
    const button: ColumnDef<T, unknown> = {
      id: DETAILS_ID,
      header: "",
      enableSorting: false,
      enableHiding: false,
      cell: ({ row }) => <DetailsButton label={folded.map(headerText).join(", ")} onOpen={() => setDetailsId(getRowId(row.original))} />,
    };
    const last = kept[kept.length - 1];
    const trailing = last && (TRAILING_IDS.has(last.id ?? "") || last.header === "");
    return trailing ? [...kept.slice(0, -1), button, last] : [...kept, button];
  }, [columns, folding, folded, getRowId]);
  const detailsRow = folding && detailsId !== null ? data.find((r) => getRowId(r) === detailsId) : undefined;
  // The wrapper's CSV button replaces the kit's at every density (same look, same place): see the header note.
  const ownCsv = enableCsv;

  return (
    <div className="bk-dt">
      <KitDataTable<T>
        {...rest}
        columns={shown}
        tableMinWidth={compact ? compactMinWidth : tableMinWidth}
        enableCsv={ownCsv ? false : enableCsv}
        toolbarExtra={
          ownCsv ? (
            <>
              {toolbarExtra}
              <CsvButton onClick={() => downloadCsv(csvFilename, toCsv(data, safeCsvColumns(csv ?? csvColumns(columns))))} />
            </>
          ) : (
            toolbarExtra
          )
        }
      />
      {detailsRow !== undefined && (
        <RowDetails row={detailsRow} title={columns.find((c) => c.meta?.compact !== "drawer")} folded={folded} onClose={() => setDetailsId(null)} />
      )}
    </div>
  );
}

/** AA-996 (audit slice 1): amount and currency as one CSV cell ("2400.00 USD"), the API's decimal string unchanged.
 *  A display-only column gets a CSV value with `accessorFn` (the kit CSV writes "" for a column without one) plus
 *  `enableSorting: false`, so the list sorts exactly as before. */
export function csvMoney(amount: string | number | null | undefined, currency: string | null | undefined): string {
  if (amount === null || amount === undefined || amount === "") return "";
  return currency ? `${amount} ${currency}` : String(amount);
}

/** Columns that are row tools, never data: left out of every CSV. */
const NON_DATA_IDS = new Set(["__select", DETAILS_ID, ...TRAILING_IDS]);

/** The kit's CSV column rule (ui/core/DataTable.tsx `exportCsv`: header text or column id; accessorFn, else accessorKey,
 *  else empty), applied to every data column of the page (row tools left out), at every density. */
export function csvColumns<T>(columns: ColumnDef<T, unknown>[]): CsvColumn<T>[] {
  return columns
    .filter((c) => !NON_DATA_IDS.has(c.id ?? ""))
    .map((c) => {
      const def = c as { accessorFn?: (r: T, i: number) => unknown; accessorKey?: string };
      return {
        header: typeof c.header === "string" ? c.header : (c.id ?? def.accessorKey ?? ""),
        value: (row: T) => {
          if (def.accessorFn) return def.accessorFn(row, 0);
          if (def.accessorKey) return (row as Record<string, unknown>)[def.accessorKey];
          return "";
        },
      };
    });
}

/** Same look as the kit's CSV button; `order: 1` puts it last in the toolbar, where the kit draws its own. */
function CsvButton({ onClick }: { onClick: () => void }) {
  return (
    <button
      type="button"
      data-testid="bk-dt-csv"
      onClick={onClick}
      style={{
        order: 1,
        display: "inline-flex",
        alignItems: "center",
        gap: 6,
        padding: "7px 12px",
        borderRadius: RADIUS.pill,
        border: `1px solid ${K.line}`,
        background: K.card,
        color: K.ink3,
        fontSize: TYPE.caption,
        fontWeight: 600,
        cursor: "pointer",
        fontFamily: sans,
      }}
    >
      <Download size={13} /> CSV
    </button>
  );
}

function headerText<T>(c: ColumnDef<T, unknown>): string {
  return typeof c.header === "string" && c.header ? c.header : (c.id ?? "");
}

function DetailsButton({ label, onOpen }: { label: string; onOpen: () => void }) {
  const t = useT(MSG);
  return (
    <button
      type="button"
      data-testid="bk-dt-details"
      aria-label={t("Show details ({0})", label)}
      title={t("Details: {0}", label)}
      onClick={(e) => {
        e.stopPropagation();
        onOpen();
      }}
      className="grid h-8 w-8 place-items-center rounded-md border border-line text-muted hover:border-accent-border hover:text-accent-deep"
    >
      <PanelRightOpen size={15} />
    </button>
  );
}

/** The row's folded columns, rendered with their own cell renderers through a one-row table (so a cell that reads
 *  `getValue()` or the row model works exactly as in the list). The first shown column heads the drawer. */
function RowDetails<T>({
  row,
  title,
  folded,
  onClose,
}: {
  row: T;
  title: ColumnDef<T, unknown> | undefined;
  folded: ColumnDef<T, unknown>[];
  onClose: () => void;
}) {
  const t = useT(MSG);
  const tx = useTx();
  const cols = useMemo(() => (title ? [title, ...folded] : folded), [title, folded]);
  const data = useMemo(() => [row], [row]);
  // The React Compiler skips TanStack's useReactTable (the kit table has the same rule off in eslint.config.mjs); this
  // drawer is small and re-renders only while open.
  // eslint-disable-next-line react-hooks/incompatible-library
  const table = useReactTable<T>({ data, columns: cols, getCoreRowModel: getCoreRowModel() });
  const cells = table.getRowModel().rows[0]?.getVisibleCells() ?? [];
  const head = title ? cells[0] : undefined;
  const body = title ? cells.slice(1) : cells;
  return (
    <Drawer open onClose={onClose} title={t("Details")} width={420}>
      <div data-testid="bk-dt-details-drawer" className="flex flex-col gap-4">
        {head && <div className="text-type-body font-semibold text-ink">{flexRender(head.column.columnDef.cell, head.getContext())}</div>}
        <dl className="flex flex-col gap-3">
          {body.map((cell) => (
            <div key={cell.id} className="flex items-baseline justify-between gap-4 border-b border-line2 pb-2">
              <dt className="shrink-0 text-type-caption font-semibold uppercase tracking-[0.06em] text-muted">{tx(headerText(cell.column.columnDef))}</dt>
              <dd className="min-w-0 text-right text-type-small text-body">{flexRender(cell.column.columnDef.cell, cell.getContext())}</dd>
            </div>
          ))}
        </dl>
      </div>
    </Drawer>
  );
}
