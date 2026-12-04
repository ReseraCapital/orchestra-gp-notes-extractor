import { useCallback, useMemo, useRef, useState } from "react";
import { AgGridReact } from "ag-grid-react";
import {
  AllCommunityModule,
  ColDef,
  GridApi,
  GridReadyEvent,
  ModuleRegistry,
  themeQuartz,
} from "ag-grid-community";
import { Download, Columns3 } from "lucide-react";
import SetFilter from "./SetFilter";
import { canonicalCol } from "../lib/colNames";

ModuleRegistry.registerModules([AllCommunityModule]);

interface Props {
  columns: string[];
  rows: Record<string, any>[];
  renderCell?: (col: string, value: any, row: Record<string, any>) => React.ReactNode;
  emptyMessage?: string;
  toolbar?: React.ReactNode;
  initialHiddenColumns?: string[];
  height?: string;
}

const NUMERIC_COLS = new Set([
  "CONFIDENCE_SCORE", "MATCH_SCORE", "SENTIMENT",
  "RAW_COUNT", "CONSOLIDATED_COUNT", "DURATION_SECONDS",
]);

const WIDE_COLS = new Set(["COMMENTARY", "TABLE_DATA", "FUNDAMENTALS", "SENTIMENT_REASON"]);

const gpTheme = themeQuartz.withParams({
  headerBackgroundColor: "#f7f7f8",
  headerTextColor: "#373943",
  fontSize: 13,
  headerFontSize: 12,
  rowBorder: { color: "#eeeef1", width: 1 },
  borderColor: "#d9dadf",
  borderRadius: 0,
  wrapperBorderRadius: 8,
});

export function DataTable({
  columns,
  rows,
  renderCell,
  emptyMessage = "No rows",
  toolbar,
  initialHiddenColumns = [],
  height = "calc(100vh - 220px)",
}: Props) {
  const gridRef = useRef<AgGridReact>(null);
  const [api, setApi] = useState<GridApi | null>(null);

  const defaultColDef = useMemo<ColDef>(
    () => ({
      sortable: true,
      resizable: true,
      minWidth: 100,
      flex: 0,
      width: 180,
      wrapHeaderText: true,
      autoHeaderHeight: true,
      // Use our Excel-style Set Filter by default for text columns.
      filter: SetFilter,
      floatingFilter: false,
    }),
    [],
  );

  const columnDefs = useMemo<ColDef[]>(
    () =>
      columns.map(col => {
        const canon = canonicalCol(col);
        const def: ColDef = {
          field: col,
          headerName: col,
          hide: initialHiddenColumns.includes(col),
        };

        // Numeric columns use AG Grid's built-in number filter + floating filter.
        if (NUMERIC_COLS.has(canon)) {
          def.filter = "agNumberColumnFilter";
          def.floatingFilter = true;
          def.width = 140;
        }

        // Wide text columns — use text filter (not set filter; too many unique values).
        if (WIDE_COLS.has(canon)) {
          def.width = 320;
          def.filter = "agTextColumnFilter";
        }

        // Custom cell renderers when the parent provides renderCell.
        if (renderCell) {
          def.cellRenderer = (params: any) =>
            renderCell(col, params.value, params.data);
        }

        return def;
      }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [columns],
  );

  const onGridReady = useCallback((e: GridReadyEvent) => {
    setApi(e.api);
  }, []);

  const exportCsv = useCallback(() => {
    api?.exportDataAsCsv({ fileName: "export.csv" });
  }, [api]);

  const autoSize = useCallback(() => {
    api?.autoSizeAllColumns();
  }, [api]);

  if (rows.length === 0) {
    return (
      <div className="card flex h-32 items-center justify-center text-sm text-ink-500">
        {emptyMessage}
      </div>
    );
  }

  return (
    <div className="card overflow-hidden">
      <div className="flex items-center gap-2 border-b border-ink-200 px-3 py-2">
        <span className="text-xs text-ink-500">
          {rows.length.toLocaleString()} rows
        </span>
        <button className="btn" onClick={exportCsv} title="Export visible data as CSV">
          <Download className="h-4 w-4" /> Export
        </button>
        <button className="btn" onClick={autoSize} title="Auto-size all columns">
          <Columns3 className="h-4 w-4" /> Fit
        </button>
        {toolbar}
      </div>
      <div style={{ height }}>
        <AgGridReact
          ref={gridRef}
          theme={gpTheme}
          columnDefs={columnDefs}
          rowData={rows}
          defaultColDef={defaultColDef}
          onGridReady={onGridReady}
          animateRows={false}
          rowBuffer={20}
          enableCellTextSelection={true}
          ensureDomOrder={true}
          suppressColumnVirtualisation={false}
        />
      </div>
    </div>
  );
}
