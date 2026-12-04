import { useState } from "react";
import { createPortal } from "react-dom";
import { Eye, Table2, X } from "lucide-react";
import { MatchTypeBadge, SentimentBadge } from "./Badges";
import { canonicalCol } from "../lib/colNames";

function CellModal({
  title,
  onClose,
  children,
}: {
  title: string;
  onClose: () => void;
  children: React.ReactNode;
}) {
  return createPortal(
    <div
      className="fixed inset-0 z-[9999] flex items-center justify-center bg-ink-900/50 p-4"
      onClick={onClose}
    >
      <div
        className="max-h-[85vh] w-full max-w-5xl overflow-auto rounded-lg bg-white p-6 shadow-2xl"
        onClick={e => e.stopPropagation()}
      >
        <div className="mb-4 flex items-center justify-between">
          <h3 className="font-semibold text-ink-900">{title}</h3>
          <button onClick={onClose} className="rounded p-1 hover:bg-ink-100">
            <X className="h-5 w-5" />
          </button>
        </div>
        {children}
      </div>
    </div>,
    document.body,
  );
}

export function ExpandableText({ value }: { value: any }) {
  const [open, setOpen] = useState(false);
  if (value == null || value === "") return <span className="text-ink-400">—</span>;
  const text = String(value);

  return (
    <>
      <div
        className="flex cursor-pointer items-center gap-1 text-ink-700 hover:text-ink-900"
        onClick={e => { e.stopPropagation(); setOpen(true); }}
      >
        <Eye className="h-3 w-3 shrink-0 text-ink-400" />
        <span className="line-clamp-2 text-xs leading-tight">{text.slice(0, 120)}</span>
      </div>
      {open && (
        <CellModal title="Commentary" onClose={() => setOpen(false)}>
          <pre className="whitespace-pre-wrap font-sans text-sm leading-relaxed text-ink-800">{text}</pre>
        </CellModal>
      )}
    </>
  );
}

export function TableDataCell({ value }: { value: any }) {
  const [open, setOpen] = useState(false);
  if (value == null || value === "") return <span className="text-ink-400">—</span>;
  const text = String(value);

  // Count how many tables are inside
  const tableCount = countTables(text);

  return (
    <>
      <button
        className="inline-flex items-center gap-1 rounded border border-ink-200 bg-ink-50 px-2 py-0.5 text-xs hover:bg-ink-100"
        onClick={e => { e.stopPropagation(); setOpen(true); }}
      >
        <Table2 className="h-3 w-3" />
        {tableCount > 1 ? `${tableCount} tables` : "View table"}
      </button>
      {open && (
        <CellModal title="Table data" onClose={() => setOpen(false)}>
          <RenderedTable text={text} />
        </CellModal>
      )}
    </>
  );
}

// The normalized fundamentals grid. Same markdown shape as TABLE_DATA (so it
// reuses RenderedTable), but always exactly one table with the same metric
// rows for every holding — hence its own label rather than a table count.
export function FundamentalsCell({ value }: { value: any }) {
  const [open, setOpen] = useState(false);
  if (value == null || value === "") return <span className="text-ink-400">—</span>;
  const text = String(value);

  return (
    <>
      <button
        className="inline-flex items-center gap-1 rounded border border-ink-200 bg-ink-50 px-2 py-0.5 text-xs hover:bg-ink-100"
        onClick={e => { e.stopPropagation(); setOpen(true); }}
      >
        <Table2 className="h-3 w-3" />
        View fundamentals
      </button>
      {open && (
        <CellModal title="Fundamentals" onClose={() => setOpen(false)}>
          <RenderedTable text={text} />
        </CellModal>
      )}
    </>
  );
}

function countTables(text: string): number {
  // Count by markdown headers or by separate pipe-table blocks
  const headers = text.split("\n").filter(l => /^#{1,4}\s+/.test(l.trim()));
  if (headers.length > 0) return headers.length;
  // Count distinct table blocks (groups of consecutive | lines)
  let count = 0;
  let inTable = false;
  for (const line of text.split("\n")) {
    if (line.trim().startsWith("|")) {
      if (!inTable) { count++; inTable = true; }
    } else if (line.trim() === "") {
      inTable = false;
    }
  }
  return Math.max(count, 1);
}

// ---------------------------------------------------------------------------
// Table rendering — splits concatenated tables into individual sections
// ---------------------------------------------------------------------------

interface Section {
  header: string | null;
  // Each separate table block detected within this section. The merge step
  // joins concatenated tables with "\n\n", and tables can also be separated
  // by a header-row column-count change — both cases produce distinct blocks.
  tableBlocks: string[][];
  plainText: string;
}

function splitTableBlocks(lines: string[]): string[][] {
  // Group consecutive `|` lines into table blocks. A blank line between two
  // `|` lines starts a new block. A column-count change in the header row
  // also starts a new block (markdown tables joined back-to-back without
  // blank lines).
  const blocks: string[][] = [];
  let current: string[] = [];
  let headerColCount: number | null = null;
  const colCount = (l: string) => l.split("|").slice(1, -1).length;
  const isSep = (l: string) => /^[\s|:\-]+$/.test(l) && l.includes("-");

  for (const line of lines) {
    const trimmed = line.trim();
    if (trimmed.startsWith("|")) {
      // If this looks like a NEW header (next line in the source is a sep
      // row, or the column count changed mid-block), close current block.
      if (current.length === 0) {
        headerColCount = colCount(trimmed);
        current.push(trimmed);
      } else {
        // If this line's column count differs significantly from the header,
        // and the previous line in current is also a `|`-line that ended a
        // logical sub-table, treat as new block.
        const cc = colCount(trimmed);
        if (
          headerColCount != null &&
          cc !== headerColCount &&
          !isSep(trimmed) &&
          // Heuristic: a row is a new header if its first cell looks like a
          // header (non-numeric, contains letters) AND the cell content
          // differs from the established header in a structural way.
          /[a-z]/i.test(trimmed.split("|")[1] || "")
        ) {
          blocks.push(current);
          current = [trimmed];
          headerColCount = cc;
        } else {
          current.push(trimmed);
        }
      }
    } else if (trimmed === "") {
      // blank line — block boundary
      if (current.length > 0) {
        blocks.push(current);
        current = [];
        headerColCount = null;
      }
    } else {
      // Non-table, non-blank line in the middle of a table block ends it
      if (current.length > 0) {
        blocks.push(current);
        current = [];
        headerColCount = null;
      }
    }
  }
  if (current.length > 0) blocks.push(current);
  return blocks.filter(b => b.length >= 2);
}

function splitMarkdownSections(text: string): Section[] {
  const allLines = text.split("\n");
  const sections: Section[] = [];
  let currentHeader: string | null = null;
  let currentLines: string[] = [];

  function flush() {
    const tableBlocks = splitTableBlocks(currentLines);
    const plain = currentLines
      .filter(l => !l.trim().startsWith("|") && l.trim() !== "" && !/^-+$/.test(l.trim()))
      .join("\n")
      .trim();
    if (tableBlocks.length > 0 || plain) {
      sections.push({ header: currentHeader, tableBlocks, plainText: plain });
    }
  }

  for (const line of allLines) {
    const headerMatch = line.match(/^#{1,4}\s+(.+)$/);
    if (headerMatch) {
      flush();
      currentHeader = headerMatch[1].trim();
      currentLines = [];
    } else {
      currentLines.push(line);
    }
  }
  flush();
  return sections;
}

function RenderedTable({ text }: { text: string }) {
  // 1. Try JSON array
  try {
    const parsed = JSON.parse(text);
    if (Array.isArray(parsed) && parsed.length > 0 && typeof parsed[0] === "object") {
      return <JsonTable data={parsed} />;
    }
  } catch {}

  // 2. Split into sections by ### headers, then split each section into
  //    distinct table blocks (separated by blank lines or column-count
  //    changes). Render each block as its own MarkdownTable.
  if (text.includes("|") && text.includes("\n")) {
    const sections = splitMarkdownSections(text);
    if (sections.length > 0) {
      return (
        <div className="space-y-6">
          {sections.map((sec, i) => (
            <div key={i} className="space-y-3">
              {sec.header && (
                <h4 className="mb-2 rounded-md bg-ink-100 px-3 py-1.5 text-sm font-semibold text-ink-800">
                  {sec.header}
                </h4>
              )}
              {sec.tableBlocks.length > 0 ? (
                sec.tableBlocks.map((lines, j) => (
                  <MarkdownTable key={j} lines={lines} />
                ))
              ) : sec.plainText ? (
                <pre className="whitespace-pre-wrap font-mono text-xs text-ink-600">{sec.plainText}</pre>
              ) : null}
            </div>
          ))}
        </div>
      );
    }
  }

  // 3. Plain text
  return <pre className="whitespace-pre-wrap font-mono text-xs">{text}</pre>;
}

function JsonTable({ data }: { data: Record<string, any>[] }) {
  const cols = Array.from(new Set(data.flatMap(r => Object.keys(r))));
  return (
    <div className="overflow-auto">
      <table className="min-w-full border-collapse text-sm">
        <thead>
          <tr className="bg-ink-50">
            {cols.map(c => (
              <th key={c} className="border border-ink-200 px-3 py-1.5 text-left font-semibold">{c}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {data.map((row, i) => (
            <tr key={i} className={i % 2 === 0 ? "" : "bg-ink-50/50"}>
              {cols.map(c => (
                <td key={c} className="border border-ink-200 px-3 py-1.5 align-top">{String(row[c] ?? "")}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function MarkdownTable({ lines }: { lines: string[] }) {
  const split = (l: string) => l.split("|").slice(1, -1).map(c => c.trim());
  const headers = split(lines[0]);

  // Skip separator row (contains ---)
  let dataStart = 1;
  for (let i = 1; i < lines.length; i++) {
    if (lines[i].includes("---")) { dataStart = i + 1; break; }
  }
  const body = lines.slice(dataStart).map(split);

  return (
    <div className="overflow-auto rounded-md border border-ink-200">
      <table className="min-w-full border-collapse text-sm">
        <thead>
          <tr className="bg-ink-50">
            {headers.map((h, i) => (
              <th key={i} className="border-b border-r border-ink-200 px-3 py-1.5 text-left text-xs font-semibold whitespace-nowrap last:border-r-0">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {body.map((row, i) => (
            <tr key={i} className={i % 2 === 0 ? "bg-white" : "bg-ink-50/40"}>
              {row.map((c, j) => (
                <td key={j} className="border-b border-r border-ink-100 px-3 py-1.5 align-top whitespace-nowrap text-xs last:border-r-0">
                  {c}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function CellAuto({ col, value }: { col: string; value: any }) {
  const c = canonicalCol(col);
  if (c === "SENTIMENT") return <SentimentBadge score={value} />;
  if (c === "MATCH_TYPE") return <MatchTypeBadge type={value} />;
  if (c === "TABLE_DATA") return <TableDataCell value={value} />;
  if (c === "FUNDAMENTALS") return <FundamentalsCell value={value} />;
  if (c === "COMMENTARY" || c === "SENTIMENT_REASON") return <ExpandableText value={value} />;
  if (value == null || value === "") return <span className="text-ink-400">—</span>;
  return <span>{String(value)}</span>;
}
