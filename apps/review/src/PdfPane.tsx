import { useEffect, useRef, useState } from "react";
import { Document, Page, pdfjs } from "react-pdf";
import type { PDFPageProxy } from "pdfjs-dist";
import {
  ChevronLeft,
  ChevronRight,
  Minus,
  Plus,
  RotateCw,
  FileSearch,
} from "lucide-react";
import { authHeaders, type SourceFragment } from "./api";
import { sourceRectangle } from "./mapping";
import "react-pdf/dist/Page/AnnotationLayer.css";
import "react-pdf/dist/Page/TextLayer.css";

pdfjs.GlobalWorkerOptions.workerSrc = new URL(
  "pdfjs-dist/build/pdf.worker.min.mjs",
  import.meta.url,
).toString();

type Props = {
  documentId: string;
  pageCount: number;
  fragments: SourceFragment[];
  precision: string;
  unavailableReason: string | null;
};

export default function PdfPane({
  documentId,
  pageCount,
  fragments,
  precision,
  unavailableReason,
}: Props) {
  const [pageIndex, setPageIndex] = useState(0);
  const [fragmentIndex, setFragmentIndex] = useState(0);
  const [zoom, setZoom] = useState(1);
  const [extraRotation, setExtraRotation] = useState(0);
  const [pdfPage, setPdfPage] = useState<PDFPageProxy | null>(null);
  const [width, setWidth] = useState(440);
  const [error, setError] = useState("");
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [source, setSource] = useState<{
    documentId: string;
    file: Blob;
  } | null>(null);
  const container = useRef<HTMLDivElement>(null);
  const selected = fragments[fragmentIndex];
  const file = source?.documentId === documentId ? source.file : null;

  useEffect(() => {
    const controller = new AbortController();
    setSource(null);
    setError("");
    async function loadSource() {
      try {
        const response = await fetch(
          `/api/documents/${documentId}/pdf-preview`,
          {
            headers: { ...authHeaders(), Accept: "application/json" },
            cache: "no-store",
            signal: controller.signal,
          },
        );
        if (!response.ok) {
          throw new Error(
            `The original PDF could not be loaded (HTTP ${response.status}).`,
          );
        }
        const payload: { data?: string } | null = await response
          .json()
          .catch(() => null);
        if (!payload?.data) {
          throw new Error("The original PDF response was empty or invalid.");
        }
        const bytes = Uint8Array.from(atob(payload.data), (character) =>
          character.charCodeAt(0),
        );
        const file = new Blob([bytes], { type: "application/pdf" });
        if (!controller.signal.aborted) setSource({ documentId, file });
      } catch (error) {
        if (!controller.signal.aborted) {
          setError(
            error instanceof Error
              ? error.message
              : "The original PDF could not be loaded.",
          );
        }
      }
    }
    void loadSource();
    return () => controller.abort();
  }, [documentId, loadAttempt]);

  useEffect(() => {
    const observer = new ResizeObserver(([entry]) =>
      setWidth(Math.max(180, entry.contentRect.width - 40)),
    );
    if (container.current) observer.observe(container.current);
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    setFragmentIndex(0);
    if (fragments[0]) setPageIndex(fragments[0].page_index);
  }, [fragments]);
  useEffect(() => {
    setPageIndex(0);
    setPdfPage(null);
  }, [documentId]);

  const rotation =
    ((pdfPage?.rotate ?? selected?.page_frame.rotation_degrees ?? 0) +
      extraRotation) %
    360;
  const viewport = pdfPage?.getViewport({
    scale: (width * zoom) / pdfPage.getViewport({ scale: 1, rotation }).width,
    rotation,
  });
  useEffect(() => {
    const highlight =
      selected &&
      container.current?.querySelector(
        `[data-fragment-id="${selected.fragment_id}"]`,
      );
    highlight?.scrollIntoView({
      block: "center",
      inline: "nearest",
      behavior: "smooth",
    });
  }, [selected?.fragment_id, pageIndex, viewport?.width, viewport?.height]);
  const onPage = (index: number) => {
    setPdfPage(null);
    setPageIndex(Math.max(0, Math.min(pageCount - 1, index)));
  };
  const moveFragment = (direction: number) => {
    const index = Math.max(
      0,
      Math.min(fragments.length - 1, fragmentIndex + direction),
    );
    setFragmentIndex(index);
    onPage(fragments[index].page_index);
  };

  return (
    <section className="pdf-pane" aria-label="Original PDF">
      <header className="pane-heading">
        <div>
          <span className="eyebrow">Source document</span>
          <h2>Original PDF</h2>
        </div>
        <span className="file-label">PDF</span>
      </header>
      <div className="pdf-controls">
        <div className="control-group">
          <button
            className="icon-button"
            aria-label="Previous PDF page"
            onClick={() => onPage(pageIndex - 1)}
            disabled={pageIndex === 0}
          >
            <ChevronLeft size={16} />
          </button>
          <label className="page-input">
            <span className="sr-only">PDF page number</span>
            <input
              aria-label="PDF page number"
              type="number"
              min={1}
              max={pageCount}
              value={pageIndex + 1}
              onChange={(event) => onPage(Number(event.target.value) - 1)}
            />
            <span>/ {pageCount}</span>
          </label>
          <button
            className="icon-button"
            aria-label="Next PDF page"
            onClick={() => onPage(pageIndex + 1)}
            disabled={pageIndex + 1 === pageCount}
          >
            <ChevronRight size={16} />
          </button>
        </div>
        <div className="control-group">
          <button
            className="icon-button"
            aria-label="Zoom out"
            onClick={() => setZoom(Math.max(0.5, zoom - 0.1))}
          >
            <Minus size={15} />
          </button>
          <span className="zoom-label">{Math.round(zoom * 100)}%</span>
          <button
            className="icon-button"
            aria-label="Zoom in"
            onClick={() => setZoom(Math.min(2.5, zoom + 0.1))}
          >
            <Plus size={15} />
          </button>
          <button
            className="icon-button"
            aria-label="Rotate PDF clockwise"
            onClick={() => setExtraRotation((extraRotation + 90) % 360)}
          >
            <RotateCw size={15} />
          </button>
        </div>
      </div>
      <div className="mapping-status" role="status">
        <span
          className={`status-dot ${precision === "exact" ? "green" : "amber"}`}
        />
        <span>
          {fragments.length
            ? `${precision.replaceAll("_", " ")} source mapping`
            : "Source location unavailable"}
        </span>
        {fragments.length > 1 && (
          <div className="fragment-controls">
            <button
              aria-label="Previous source fragment"
              disabled={fragmentIndex === 0}
              onClick={() => moveFragment(-1)}
            >
              <ChevronLeft size={14} />
            </button>
            <span>
              Fragment {fragmentIndex + 1} of {fragments.length}
            </span>
            <button
              aria-label="Next source fragment"
              disabled={fragmentIndex + 1 === fragments.length}
              onClick={() => moveFragment(1)}
            >
              <ChevronRight size={14} />
            </button>
          </div>
        )}
      </div>
      <div className="pdf-scroll" ref={container}>
        {error ? (
          <div className="empty-state">
            <FileSearch size={30} />
            <p role="alert">{error}</p>
            <button
              className="secondary-button"
              onClick={() => setLoadAttempt((attempt) => attempt + 1)}
            >
              Retry PDF preview
            </button>
          </div>
        ) : !file ? (
          <div className="loading-state">Loading source PDF…</div>
        ) : (
          <Document
            key={documentId}
            file={file}
            onSourceError={() =>
              setError("The original PDF could not be read.")
            }
            onLoadError={() =>
              setError("The original PDF could not be loaded.")
            }
            loading={<div className="loading-state">Loading source PDF…</div>}
          >
            <div
              className="pdf-page"
              style={
                viewport
                  ? { width: viewport.width, height: viewport.height }
                  : undefined
              }
            >
              <Page
                pageNumber={pageIndex + 1}
                width={width * zoom}
                rotate={rotation}
                onLoadSuccess={setPdfPage}
                renderAnnotationLayer={false}
                renderTextLayer={true}
                loading={<div className="loading-state">Rendering page…</div>}
              />
              {viewport &&
                fragments
                  .filter((fragment) => fragment.page_index === pageIndex)
                  .map((fragment) => {
                    const box = sourceRectangle(fragment, viewport);
                    return (
                      box && (
                        <div
                          key={fragment.fragment_id}
                          className={`source-highlight ${fragment.mapping_precision}`}
                          style={box}
                          data-fragment-id={fragment.fragment_id}
                          aria-label={`Source highlight on PDF page ${pageIndex + 1}`}
                        />
                      )
                    );
                  })}
            </div>
          </Document>
        )}
        {!fragments.length && (
          <p className="source-note">
            {unavailableReason ||
              "Select a section or paragraph to inspect its saved source mapping."}
          </p>
        )}
      </div>
      <footer className="pdf-footer">
        <FileSearch size={14} />
        <span>Original inputs are preserved unchanged</span>
        <span>Page {pageIndex + 1}</span>
      </footer>
    </section>
  );
}
