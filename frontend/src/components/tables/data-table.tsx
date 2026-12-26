"use client";

// Shared — used by several features (not tied to one of F1–F25)

import { useState } from "react";
import {
  flexRender, getCoreRowModel, getPaginationRowModel, getSortedRowModel,
  useReactTable, type ColumnDef, type SortingState,
} from "@tanstack/react-table";
import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { PaginationBar } from "@/components/common/pagination-bar";
import { PAGE_SIZE } from "@/lib/pagination";
import { cn } from "@/lib/utils";

// ============================================================
// Generic enterprise DataTable: sortable columns + pagination
// (10 rows per page, shared PaginationBar)
// ============================================================

export interface DataTableProps<TData> {
  columns: ColumnDef<TData, unknown>[];
  data: TData[];
  pageSize?: number;
  className?: string;
  onRowClick?: (row: TData) => void;
  emptyMessage?: string;
  /** What the rows are, for the pagination summary ("Showing 1–10 of 42 users"). */
  noun?: string;
}

export function DataTable<TData>({
  columns, data, pageSize = PAGE_SIZE, className, onRowClick, emptyMessage = "No records found.", noun = "records",
}: DataTableProps<TData>) {
  const [sorting, setSorting] = useState<SortingState>([]);

  const table = useReactTable({
    data,
    columns,
    state: { sorting },
    onSortingChange: setSorting,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    getPaginationRowModel: getPaginationRowModel(),
    initialState: { pagination: { pageSize } },
  });

  const pageCount = table.getPageCount();
  const { pageIndex } = table.getState().pagination;
  const total = table.getPrePaginationRowModel().rows.length;

  return (
    <div className={cn("overflow-hidden rounded-xl border border-border/70 bg-card shadow-card", className)}>
      <div className="overflow-x-auto scroll-slim">
        <Table>
          <TableHeader>
            {table.getHeaderGroups().map((hg) => (
              <TableRow key={hg.id} className="border-border/70 bg-muted/50/80 hover:bg-muted/50/80">
                {hg.headers.map((header) => {
                  const canSort = header.column.getCanSort();
                  const sorted = header.column.getIsSorted();
                  return (
                    <TableHead key={header.id} className="h-9 px-4 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                      {canSort ? (
                        <button
                          className="inline-flex items-center gap-1 uppercase transition-colors hover:text-foreground"
                          onClick={header.column.getToggleSortingHandler()}
                        >
                          {flexRender(header.column.columnDef.header, header.getContext())}
                          {sorted === "asc" ? <ArrowUp className="h-3 w-3 text-brand" /> :
                            sorted === "desc" ? <ArrowDown className="h-3 w-3 text-brand" /> :
                              <ArrowUpDown className="h-3 w-3 opacity-40" />}
                        </button>
                      ) : (
                        flexRender(header.column.columnDef.header, header.getContext())
                      )}
                    </TableHead>
                  );
                })}
              </TableRow>
            ))}
          </TableHeader>
          <TableBody>
            {table.getRowModel().rows.length ? (
              table.getRowModel().rows.map((row) => (
                <TableRow
                  key={row.id}
                  className={cn("border-border/60 transition-colors hover:bg-brand-soft/30", onRowClick && "cursor-pointer")}
                  onClick={onRowClick ? () => onRowClick(row.original) : undefined}
                >
                  {row.getVisibleCells().map((cell) => (
                    <TableCell key={cell.id} className="px-4 py-3 text-[13px]">
                      {flexRender(cell.column.columnDef.cell, cell.getContext())}
                    </TableCell>
                  ))}
                </TableRow>
              ))
            ) : (
              <TableRow>
                <TableCell colSpan={columns.length} className="px-4 py-10 text-center text-xs text-muted-foreground">
                  {emptyMessage}
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      </div>
      <PaginationBar
        page={pageIndex + 1}
        pageCount={pageCount}
        total={total}
        from={total ? pageIndex * pageSize + 1 : 0}
        to={Math.min(total, (pageIndex + 1) * pageSize)}
        onPageChange={(p) => table.setPageIndex(p - 1)}
        noun={noun}
        className="border-t border-border/70 px-4"
      />
    </div>
  );
}
