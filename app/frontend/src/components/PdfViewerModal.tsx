import { createPortal } from "react-dom";
import { FileText, X } from "lucide-react";
import { pdfFileUrl } from "../api/client";

/** Inline viewer for a cached PDF (served by GET /api/pdfs/file/{filename}). */
export function PdfViewerModal({ filename, onClose }: { filename: string; onClose: () => void }) {
  const url = pdfFileUrl(filename);
  return createPortal(
    <div className="fixed inset-0 z-[9999] flex flex-col bg-ink-900/60 p-4" onClick={onClose}>
      <div
        className="mx-auto flex w-full max-w-5xl flex-1 flex-col overflow-hidden rounded-xl bg-white shadow-2xl"
        onClick={e => e.stopPropagation()}
      >
        <div className="flex items-center gap-3 border-b border-ink-200 px-4 py-3">
          <FileText className="h-4 w-4 shrink-0 text-ink-400" />
          <span className="flex-1 truncate text-sm font-medium">{filename}</span>
          <a className="btn btn-sm" href={url} target="_blank" rel="noreferrer">
            Open in new tab
          </a>
          <button className="btn btn-ghost btn-sm" onClick={onClose}>
            <X className="h-4 w-4" />
          </button>
        </div>
        <iframe src={url} className="h-full w-full flex-1 border-0 bg-ink-100" title={filename} />
      </div>
    </div>,
    document.body,
  );
}
