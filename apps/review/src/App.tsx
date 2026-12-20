import {
  lazy,
  Suspense,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  AlertCircle,
  ArrowDownToLine,
  BookOpen,
  Check,
  ChevronDown,
  ChevronRight,
  CircleHelp,
  FileText,
  Layers3,
  Link2,
  PanelLeft,
  Play,
  Search,
  ShieldCheck,
  Upload,
  X,
} from "lucide-react";
import {
  api,
  authHeaders,
  download,
  type Config,
  type DocumentBlock,
  type DocumentSummary,
  type Run,
  type Section,
  type SectionView,
  type SourceFragment,
  type Structure,
  type Usage,
} from "./api";
import UploadDialog from "./UploadDialog";

const PdfPane = lazy(() => import("./PdfPane"));

function AssetImage({
  documentId,
  uri,
  alt,
}: {
  documentId: string;
  uri: string;
  alt: string;
}) {
  const [url, setUrl] = useState("");
  useEffect(() => {
    let active = true;
    let objectUrl = "";
    if (
      uri.startsWith("http:") ||
      uri.startsWith("https:") ||
      uri.includes("..")
    )
      return;
    fetch(`/api/documents/${documentId}/assets/${uri}`, {
      headers: authHeaders(),
    })
      .then(async (response) => {
        if (!response.ok) return;
        objectUrl = URL.createObjectURL(await response.blob());
        if (active) setUrl(objectUrl);
      })
      .catch(() => {});
    return () => {
      active = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [documentId, uri]);
  return url ? (
    <img src={url} alt={alt} loading="lazy" />
  ) : (
    <span className="missing-image">Image unavailable · {alt}</span>
  );
}

function BlockContent({
  block,
  documentId,
  original,
}: {
  block: DocumentBlock;
  documentId: string;
  original: boolean;
}) {
  return (
    <Markdown
      remarkPlugins={[remarkGfm]}
      components={{
        img: (props) => (
          <AssetImage
            documentId={documentId}
            uri={props.src || ""}
            alt={props.alt || "Document image"}
          />
        ),
        a: (props) => (
          <a
            href={props.href}
            target="_blank"
            rel="noopener noreferrer"
            onClick={(event) => event.stopPropagation()}
          >
            {props.children}
          </a>
        ),
      }}
    >
      {original ? (block.original_markdown ?? block.markdown) : block.markdown}
    </Markdown>
  );
}

export default function App() {
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [documentId, setDocumentId] = useState("");
  const [structure, setStructure] = useState<Structure | null>(null);
  const [sectionId, setSectionId] = useState("");
  const [section, setSection] = useState<SectionView | null>(null);
  const [selectedBlockId, setSelectedBlockId] = useState("");
  const [fragments, setFragments] = useState<SourceFragment[]>([]);
  const [precision, setPrecision] = useState("unresolved");
  const [reason, setReason] = useState<string | null>(null);
  const [usage, setUsage] = useState<Usage | null>(null);
  const [config, setConfig] = useState<Config | null>(null);
  const [profile, setProfile] = useState("openai");
  const [mode, setMode] = useState("model");
  const [storedJob, setJob] = useState<Run | null>(null);
  const [error, setError] = useState("");
  const [search, setSearch] = useState("");
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const [view, setView] = useState<"corrected" | "original" | "edits">(
    "corrected",
  );
  const [edits, setEdits] = useState<Array<Record<string, any>>>([]);
  const [uploadOpen, setUploadOpen] = useState(false);
  const [leftWidth, setLeftWidth] = useState(21);
  const [rightWidth, setRightWidth] = useState(39);
  const [costOpen, setCostOpen] = useState(false);
  const treeContainer = useRef<HTMLDivElement>(null);
  const workspace = useRef<HTMLDivElement>(null);
  const activeDocument = useRef(documentId);
  activeDocument.current = documentId;
  const sourceRequest = useRef<AbortController | null>(null);
  const job = storedJob?.document_id === documentId ? storedJob : null;
  const busy = job?.status === "queued" || job?.status === "running";

  const refreshDocuments = useCallback(async () => {
    const result = await api<DocumentSummary[]>("/documents");
    setDocuments(result);
    setDocumentId(
      (previous) =>
        previous ||
        result.find((document) => document.fixture)?.id ||
        result[0]?.id ||
        "",
    );
  }, []);
  const refreshConfig = useCallback(async () => {
    try {
      const result = await api<Config>("/config");
      setConfig(result);
      return result;
    } catch (error) {
      setConfig(null);
      throw error;
    }
  }, []);
  useEffect(() => {
    refreshDocuments().catch((error) => setError(error.message));
    refreshConfig()
      .then((result) => {
        setProfile(result.default_profile);
      })
      .catch((error) => setError(error.message));
  }, [refreshDocuments, refreshConfig]);
  useEffect(() => {
    const refresh = () => {
      refreshConfig().catch((error) => setError(error.message));
    };
    window.addEventListener("focus", refresh);
    return () => window.removeEventListener("focus", refresh);
  }, [refreshConfig]);

  const refreshReview = useCallback(async (id: string) => {
    const [nextStructure, nextUsage, nextEdits] = await Promise.all([
      api<Structure>(`/documents/${id}/structure`),
      api<Usage>(`/documents/${id}/usage`),
      api<Array<Record<string, any>>>(`/documents/${id}/edits`),
    ]);
    if (id !== activeDocument.current) return;
    setStructure(nextStructure);
    setUsage(nextUsage);
    setEdits(nextEdits);
    setSectionId((previous) =>
      nextStructure.sections.some((section) => section.section_id === previous)
        ? previous
        : previous === "document"
          ? previous
          : nextStructure.sections[0]?.section_id || "document",
    );
    setJob(nextUsage.runs[0] || null);
  }, []);
  useEffect(() => {
    if (!documentId) return;
    setStructure(null);
    setSection(null);
    setSectionId("");
    setFragments([]);
    setSelectedBlockId("");
    setJob(null);
    setUsage(null);
    setEdits([]);
    sourceRequest.current?.abort();
    setError("");
    refreshReview(documentId).catch((error) => {
      if (documentId === activeDocument.current) setError(error.message);
    });
  }, [documentId, refreshReview]);

  useEffect(() => {
    if (!structure || structure.document_id !== documentId || !sectionId)
      return;
    const controller = new AbortController();
    setSection(null);
    setSelectedBlockId("");
    api<SectionView>(
      `/documents/${documentId}/sections/${sectionId}?revision_id=${structure.revision_id}`,
      { signal: controller.signal },
    )
      .then((result) => {
        setSection(result);
        const first = result.blocks.find(
          (block) => block.source_fragments.length > 0,
        );
        setFragments(first?.source_fragments || []);
        setPrecision(first?.mapping_precision || "unresolved");
        setReason(first?.unresolved_reason || null);
      })
      .catch((error) => {
        if (error.name !== "AbortError") setError(error.message);
      });
    return () => controller.abort();
  }, [sectionId, structure?.revision_id, documentId]);

  useEffect(() => {
    if (!job || !busy) return;
    const timer = setInterval(() => {
      Promise.all([
        api<Run>(`/runs/${job.id}`),
        api<Usage>(`/documents/${documentId}/usage`),
      ])
        .then(([next, nextUsage]) => {
          if (
            documentId !== activeDocument.current ||
            next.document_id !== documentId
          )
            return;
          setJob(next);
          setUsage(nextUsage);
          if (!["queued", "running"].includes(next.status))
            refreshReview(documentId).catch((error) => setError(error.message));
        })
        .catch((error) => {
          if (documentId === activeDocument.current) setError(error.message);
        });
    }, 1000);
    return () => clearInterval(timer);
  }, [job?.id, busy, documentId, refreshReview]);

  const selectBlock = async (block: DocumentBlock) => {
    sourceRequest.current?.abort();
    const controller = new AbortController();
    sourceRequest.current = controller;
    setSelectedBlockId(block.block_id);
    try {
      const source = await api<{
        fragments: SourceFragment[];
        precision: string;
        unresolved_reason: string | null;
      }>(
        `/documents/${documentId}/blocks/${block.block_id}/sources?revision_id=${structure!.revision_id}`,
        { signal: controller.signal },
      );
      setFragments(source.fragments);
      setPrecision(source.precision);
      setReason(source.unresolved_reason);
    } catch (error) {
      if ((error as Error).name !== "AbortError")
        setError((error as Error).message);
    }
  };

  const flattened = useMemo(() => {
    const all = structure?.sections || [];
    const byId = new Map(all.map((section) => [section.section_id, section]));
    return all.filter((section) => {
      if (search)
        return section.title.toLowerCase().includes(search.toLowerCase());
      let parent = section.parent_section_id;
      while (parent) {
        if (collapsed.has(parent)) return false;
        parent = byId.get(parent)?.parent_section_id || null;
      }
      return true;
    });
  }, [structure, collapsed, search]);
  const virtual = useVirtualizer({
    count: flattened.length,
    getScrollElement: () => treeContainer.current,
    estimateSize: () => 39,
    overscan: 8,
  });
  const resize =
    (side: "left" | "right", start: number) =>
    (event: React.PointerEvent<HTMLElement>) => {
      const origin = event.clientX;
      event.currentTarget.setPointerCapture(event.pointerId);
      const element = event.currentTarget;
      const move = (moveEvent: PointerEvent) => {
        const width = workspace.current?.clientWidth || 1;
        const value = Math.max(
          side === "left" ? 15 : 25,
          Math.min(
            side === "left" ? 32 : 50,
            start +
              ((moveEvent.clientX - origin) / width) *
                100 *
                (side === "left" ? 1 : -1),
          ),
        );
        (side === "left" ? setLeftWidth : setRightWidth)(value);
      };
      const stop = () => {
        element.removeEventListener("pointermove", move);
        element.removeEventListener("pointerup", stop);
      };
      element.addEventListener("pointermove", move);
      element.addEventListener("pointerup", stop, { once: true });
    };
  const selectedFindings =
    structure?.findings.filter((finding) =>
      finding.evidence.some((evidence) =>
        evidence.block_ids.some(
          (id) =>
            sectionId === "document" ||
            section?.section?.block_ids.includes(id),
        ),
      ),
    ) || [];
  const manualFixture =
    structure?.fixture &&
    structure.processing.created_with === "synthetic-fixture-generator";
  const rawExtraction = Boolean(
    structure && structure.revision_id === structure.raw_revision_id,
  );
  const extractionSetupRequired =
    job?.mode === "extraction" &&
    job.status === "failed" &&
    config?.extraction_setup.ready === false;
  const previousExtractionBackend =
    job?.mode === "extraction" &&
    job.status === "failed" &&
    config?.extraction_backend === "docling" &&
    job.profile_id !== "docling_local";
  const status = busy
    ? job!.stage
    : job?.status === "failed"
      ? extractionSetupRequired
        ? "Extraction setup required"
        : previousExtractionBackend
          ? "Ready to resume"
          : "Processing failed"
      : manualFixture
        ? "Reviewed fixture"
        : structure && !structure.block_count
          ? "Markdown pending"
          : rawExtraction
            ? "Ready for correction"
            : structure?.findings.length || job?.status === "review_required"
              ? "Needs review"
              : "Ready for review";
  const cost =
    usage &&
    Object.entries(usage.totals)
      .map(([currency, amount]) => `${currency} ${Number(amount).toFixed(4)}`)
      .join(" · ");

  return (
    <div className="app-shell">
      <header className="app-header">
        <div className="brand">
          <span className="brand-icon">
            <Layers3 size={22} />
          </span>
          <div>
            <strong>Contract review</strong>
            <span>Document correction workspace</span>
          </div>
        </div>
        <div className="header-actions">
          <span className="local-badge">
            <span className={`status-dot ${config ? "green" : "amber"}`} />
            {config ? "Backend connected" : "Connecting to backend"}
          </span>
          <button
            className="button secondary"
            onClick={() => {
              setUploadOpen(true);
              refreshConfig().catch((error) => setError(error.message));
            }}
          >
            <Upload size={16} />
            Import document
          </button>
        </div>
      </header>
      <div className="document-toolbar">
        <div className="document-title">
          <FileText size={22} />
          <div>
            <h1>{structure?.title || "Document workspace"}</h1>
            <p>
              {structure
                ? `${structure.page_count} pages · ${structure.block_count} content blocks`
                : "Select or import a document"}
              {structure?.fixture && " · Synthetic demonstration"}
            </p>
          </div>
        </div>
        <div className="toolbar-actions">
          <span
            className={`review-status ${job?.status === "failed" ? "failure" : ""}`}
          >
            <span className={`status-dot ${busy ? "blue" : "green"}`} />
            {busy ? "Processing" : status}
          </span>
          <button
            className="button secondary"
            disabled={!documentId || !structure?.block_count}
            onClick={() =>
              download(
                `/documents/${documentId}/export`,
                "document-review.zip",
              ).catch((error) => setError(error.message))
            }
          >
            <ArrowDownToLine size={16} />
            Export <span className="desktop-label">bundle</span>
          </button>
        </div>
      </div>
      {error && (
        <div className="notice error" role="alert">
          <AlertCircle size={16} />
          <span>{error}</span>
          <button aria-label="Dismiss error" onClick={() => setError("")}>
            <X size={16} />
          </button>
        </div>
      )}
      {error.includes("access token") && (
        <form
          className="token-form"
          onSubmit={(event) => {
            event.preventDefault();
            const form = new FormData(event.currentTarget);
            sessionStorage.setItem(
              "review-access-token",
              String(form.get("token")),
            );
            location.reload();
          }}
        >
          <input
            name="token"
            type="password"
            aria-label="Review access token"
            placeholder="Review access token"
          />
          <button className="button secondary">Connect</button>
        </form>
      )}
      {job?.error && (
        <div className="notice" role="status">
          <AlertCircle size={16} />
          <div>
            {job.mode === "extraction" && !config ? (
              <span>
                Connect to the backend to check the current extraction setup.
              </span>
            ) : extractionSetupRequired &&
              config?.extraction_setup.issues.length ? (
              <>
                <strong>Extraction setup required</strong>
                <ul>
                  {config.extraction_setup.issues.map((issue) => (
                    <li key={issue}>{issue}</li>
                  ))}
                </ul>
                <p>
                  Update the backend configuration, restart the API and worker,
                  then resume this run. Your uploaded PDF is saved.
                </p>
              </>
            ) : previousExtractionBackend ? (
              <span>
                Local Docling extraction is ready. Resume this run to process
                your saved PDF locally.
              </span>
            ) : (
              <span>{job.error}</span>
            )}
          </div>
          {["failed", "cancelled"].includes(job.status) && (
            <button
              onClick={() =>
                api<Run>(`/runs/${job.id}/resume`, { method: "POST" })
                  .then(setJob)
                  .catch((error) => setError(error.message))
              }
            >
              Resume run
            </button>
          )}
        </div>
      )}
      <div
        className="workspace"
        ref={workspace}
        style={{
          gridTemplateColumns: `${leftWidth}% 5px minmax(200px, 1fr) 5px ${rightWidth}%`,
        }}
      >
        <aside className="outline-pane" aria-label="Document outline">
          <div className="document-picker">
            <label htmlFor="document-select">WORKSPACE DOCUMENT</label>
            <select
              id="document-select"
              value={documentId}
              onChange={(event) => setDocumentId(event.target.value)}
            >
              {documents.map((document) => (
                <option key={document.id} value={document.id}>
                  {document.title}
                  {document.fixture ? " (fixture)" : ""}
                </option>
              ))}
            </select>
          </div>
          <div className="outline-heading">
            <h2>
              <BookOpen size={17} />
              Document outline
            </h2>
            <span>{structure?.sections.length || 0}</span>
          </div>
          <label className="heading-search">
            <Search size={16} />
            <input
              aria-label="Search headings"
              placeholder="Search headings…"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
            />
          </label>
          {!search && (
            <button
              className={`full-document ${sectionId === "document" ? "active" : ""}`}
              onClick={() => setSectionId("document")}
            >
              <FileText size={15} /> Full document
            </button>
          )}
          <div
            className="tree"
            ref={treeContainer}
            role="tree"
            aria-label="Chapters and sections"
          >
            <div
              style={{ height: virtual.getTotalSize(), position: "relative" }}
            >
              {virtual.getVirtualItems().map((item) => {
                const node = flattened[item.index];
                const hasChildren = node.child_section_ids.length > 0;
                return (
                  <div
                    key={node.section_id}
                    className={`tree-row ${sectionId === node.section_id ? "selected" : ""}`}
                    style={{
                      height: item.size,
                      transform: `translateY(${item.start}px)`,
                      paddingLeft: 9 + Math.min(node.level - 1, 4) * 12,
                    }}
                  >
                    <button
                      className="tree-toggle"
                      aria-label={`${collapsed.has(node.section_id) ? "Expand" : "Collapse"} ${node.title}`}
                      onClick={() =>
                        setCollapsed((previous) => {
                          const next = new Set(previous);
                          next.has(node.section_id)
                            ? next.delete(node.section_id)
                            : next.add(node.section_id);
                          return next;
                        })
                      }
                      disabled={!hasChildren}
                    >
                      {hasChildren ? (
                        collapsed.has(node.section_id) ? (
                          <ChevronRight size={14} />
                        ) : (
                          <ChevronDown size={14} />
                        )
                      ) : (
                        <span className="tree-bullet" />
                      )}
                    </button>
                    <button
                      role="treeitem"
                      aria-selected={sectionId === node.section_id}
                      aria-level={node.level}
                      onClick={() => setSectionId(node.section_id)}
                      title={node.title}
                    >
                      <span>{node.title}</span>
                      {structure?.findings.some((finding) =>
                        finding.evidence.some(
                          (evidence) =>
                            evidence.section_ids.includes(node.section_id) ||
                            evidence.block_ids.some((id) =>
                              node.block_ids.includes(id),
                            ),
                        ),
                      ) && (
                        <span
                          className="review-marker"
                          title="Review required"
                        />
                      )}
                    </button>
                  </div>
                );
              })}
            </div>
            {!flattened.length && (
              <p className="tree-empty">
                {search
                  ? "No matching headings"
                  : structure && !structure.block_count
                    ? "Waiting for Markdown extraction"
                    : "No headings yet"}
              </p>
            )}
          </div>
          <div className="outline-help">
            <Link2 size={16} />
            <p>
              Select a section, then a paragraph to locate its original source.
            </p>
          </div>
        </aside>
        <div
          className="panel-resizer"
          role="separator"
          aria-label="Resize outline panel"
          aria-orientation="vertical"
          tabIndex={0}
          onPointerDown={resize("left", leftWidth)}
          onKeyDown={(event) => {
            if (event.key === "ArrowRight")
              setLeftWidth(Math.min(32, leftWidth + 1));
            if (event.key === "ArrowLeft")
              setLeftWidth(Math.max(15, leftWidth - 1));
          }}
        />
        <main className="content-pane" aria-label="Document content">
          <header className="pane-heading">
            <div>
              <span className="eyebrow">
                {section?.section?.numbering_label
                  ? `Section ${section.section.numbering_label}`
                  : "Document content"}
              </span>
              <h2>
                {section?.section?.title ||
                  (sectionId === "document"
                    ? structure?.title
                    : "Select a section")}
              </h2>
            </div>
            <span className="section-page-label">
              {section?.section?.source_page_start != null
                ? `pp. ${section.section.source_page_start + 1}–${(section.section.source_page_end ?? section.section.source_page_start) + 1}`
                : sectionId === "document"
                  ? `${structure?.page_count || 0} pages`
                  : "Unresolved source"}
            </span>
          </header>
          <nav className="content-tabs" aria-label="Content view">
            {(["corrected", "original", "edits"] as const).map((tab) => (
              <button
                key={tab}
                className={view === tab ? "active" : ""}
                onClick={() => setView(tab)}
              >
                {tab === "corrected"
                  ? rawExtraction
                    ? "Extracted Markdown"
                    : "Corrected"
                  : tab === "original"
                    ? "Original extraction"
                    : "Edits & issues"}
                {tab === "edits" && selectedFindings.length > 0 && (
                  <span>{selectedFindings.length}</span>
                )}
              </button>
            ))}
          </nav>
          <div className="content-scroll">
            {manualFixture && (
              <div className="fixture-note">
                <ShieldCheck size={15} />
                <span>
                  Manually specified fixture results. No model calls were made
                  to create this example.
                </span>
              </div>
            )}
            {view === "edits" ? (
              <div className="review-details">
                <h3>Validation findings</h3>
                {selectedFindings.length ? (
                  selectedFindings.map((finding) => (
                    <article className="finding" key={finding.finding_id}>
                      <AlertCircle size={16} />
                      <div>
                        <strong>
                          {finding.code.replaceAll("_", " ").toLowerCase()}
                        </strong>
                        <p>{finding.message}</p>
                      </div>
                    </article>
                  ))
                ) : (
                  <p className="muted">
                    No recorded findings for this section.
                  </p>
                )}
                <h3>Correction history</h3>
                {edits
                  .filter((edit) =>
                    (
                      edit.preconditions?.required_block_ids ||
                      edit.intent?.target_block_ids ||
                      []
                    ).some(
                      (id: string) =>
                        sectionId === "document" ||
                        section?.section?.block_ids.includes(id),
                    ),
                  )
                  .map((edit, index) => (
                    <article
                      className="edit-card"
                      key={edit.operation_id || index}
                    >
                      <span className={`edit-status ${edit.status}`}>
                        {edit.status}
                      </span>
                      <strong>
                        {(
                          edit.edit_type ||
                          edit.intent?.edit_type ||
                          "Edit"
                        ).replaceAll("_", " ")}
                      </strong>
                      <p>
                        {edit.reason ||
                          edit.evidence?.[0]?.rationale ||
                          edit.intent?.reason}
                      </p>
                    </article>
                  ))}
              </div>
            ) : section && section.total > 0 ? (
              <div className="markdown-document">
                <div className="reading-hint">
                  <span className="status-dot blue" />
                  Click any paragraph to view its PDF source
                </div>
                {section.blocks.map((block) => (
                  <article
                    key={block.block_id}
                    role="button"
                    tabIndex={0}
                    aria-label={`Select ${block.block_type} ${block.block_id}`}
                    aria-pressed={selectedBlockId === block.block_id}
                    data-block-id={block.block_id}
                    className={`document-block ${block.block_type} ${selectedBlockId === block.block_id ? "selected-block" : ""}`}
                    onClick={() => selectBlock(block)}
                    onKeyDown={(event) => {
                      if (event.key === "Enter" || event.key === " ") {
                        event.preventDefault();
                        selectBlock(block);
                      }
                    }}
                  >
                    <BlockContent
                      block={block}
                      documentId={documentId}
                      original={view === "original"}
                    />
                    <div className="block-source">
                      <Link2 size={11} />
                      {block.source_fragments.length
                        ? [
                            ...new Set(
                              block.source_fragments.map(
                                (fragment) => `p. ${fragment.page_index + 1}`,
                              ),
                            ),
                          ].join(" · ")
                        : "Source unresolved"}
                      {block.source_fragments.length > 1 && (
                        <span>Multiple source fragments</span>
                      )}
                    </div>
                  </article>
                ))}
                {section.blocks.length < section.total && (
                  <button
                    className="button secondary"
                    onClick={() =>
                      api<SectionView>(
                        `/documents/${documentId}/sections/${sectionId}?revision_id=${structure!.revision_id}&offset=${section.blocks.length}`,
                      )
                        .then((next) =>
                          setSection({
                            ...next,
                            blocks: [...section.blocks, ...next.blocks],
                          }),
                        )
                        .catch((error) => setError(error.message))
                    }
                  >
                    Load more blocks
                  </button>
                )}
                {!!section.section?.child_section_ids.length && (
                  <div className="subsection-links">
                    <h3>In this section</h3>
                    {section.section?.child_section_ids.map((id) => (
                      <button key={id} onClick={() => setSectionId(id)}>
                        {
                          structure?.sections.find(
                            (section) => section.section_id === id,
                          )?.title
                        }
                        <ChevronRight size={16} />
                      </button>
                    ))}
                  </div>
                )}
              </div>
            ) : (
              <div className="empty-state">
                <FileText size={32} />
                <p>
                  {structure
                    ? !structure.block_count
                      ? busy && job?.mode === "extraction"
                        ? "Creating Markdown from the PDF…"
                        : "The PDF is uploaded. Complete PDF extraction to create its Markdown."
                      : "Select a section from the outline."
                    : "Loading document…"}
                </p>
              </div>
            )}
          </div>
          <footer className="content-footer">
            <Check size={14} />
            <span>Saved revision {structure?.revision_id.slice(-8)}</span>
            <span>{section?.blocks.length || 0} blocks</span>
          </footer>
        </main>
        <div
          className="panel-resizer"
          role="separator"
          aria-label="Resize PDF panel"
          aria-orientation="vertical"
          tabIndex={0}
          onPointerDown={resize("right", rightWidth)}
          onKeyDown={(event) => {
            if (event.key === "ArrowRight")
              setRightWidth(Math.max(25, rightWidth - 1));
            if (event.key === "ArrowLeft")
              setRightWidth(Math.min(50, rightWidth + 1));
          }}
        />
        {documentId && (
          <Suspense
            fallback={<div className="loading-state">Loading PDF viewer…</div>}
          >
            <PdfPane
              documentId={documentId}
              pageCount={structure?.page_count || 1}
              fragments={fragments}
              precision={precision}
              unavailableReason={reason}
            />
          </Suspense>
        )}
      </div>
      <footer className={`processing-panel ${costOpen ? "expanded" : ""}`}>
        <div className="processing-bar">
          <div className="processing-state">
            <span className={`status-dot ${busy ? "blue" : "green"}`} />
            <strong>{busy ? job!.stage : "Processing & usage"}</strong>
            <button
              className="text-button"
              aria-expanded={costOpen}
              onClick={() => setCostOpen(!costOpen)}
            >
              {cost || "Zero recorded API spend"}
              <ChevronDown size={14} />
            </button>
          </div>
          <div className="run-controls">
            <select
              aria-label="Correction mode"
              value={mode}
              onChange={(event) => setMode(event.target.value)}
              disabled={busy}
            >
              <option value="model">Model correction</option>
              <option value="deterministic">Deterministic baseline</option>
              <option value="extraction">PDF extraction</option>
            </select>
            <select
              aria-label="Model provider"
              value={mode === "extraction" ? "extraction" : profile}
              onChange={(event) => setProfile(event.target.value)}
              disabled={busy || mode === "extraction"}
            >
              {mode === "extraction" ? (
                <option value="extraction">
                  {config?.extraction_model || "Loading extractor…"}
                </option>
              ) : (
                config?.profiles.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.model} (
                    {item.residency === "local" ? "local" : "API key required"})
                  </option>
                ))
              )}
            </select>
            {busy ? (
              <button
                className="button secondary"
                onClick={() =>
                  api(`/runs/${job.id}/cancel`, { method: "POST" }).catch(
                    (error) => setError(error.message),
                  )
                }
              >
                Cancel run
              </button>
            ) : (
              <button
                className="button primary"
                disabled={
                  !documentId ||
                  (mode !== "extraction" && !structure?.block_count)
                }
                onClick={async () => {
                  setError("");
                  try {
                    setJob(
                      await api<Run>(
                        `/documents/${documentId}/${mode === "extraction" ? "extract" : "runs"}`,
                        {
                          method: "POST",
                          headers: { "Content-Type": "application/json" },
                          body: JSON.stringify({
                            profile_id: profile,
                            mode: mode === "extraction" ? undefined : mode,
                            idempotency_key: crypto.randomUUID(),
                          }),
                        },
                      ),
                    );
                  } catch (error) {
                    setError((error as Error).message);
                  }
                }}
              >
                <Play size={14} />
                {mode === "extraction" ? "Run extraction" : "Run correction"}
              </button>
            )}
          </div>
        </div>
        {busy && (
          <div className="job-progress">
            <div style={{ width: `${job.progress}%` }} />
          </div>
        )}
        {costOpen && (
          <div className="cost-details">
            <div>
              <span>Total API spend</span>
              <strong>{cost || "0.00"}</strong>
              <small>
                {usage?.unknown_cost_calls || 0} calls with unknown cost
              </small>
            </div>
            <div>
              <span>Model calls</span>
              <strong>{usage?.calls.length || 0}</strong>
              <small>
                {((usage?.latency_ms || 0) / 1000).toFixed(1)} seconds of model
                latency
              </small>
            </div>
            <div>
              <span>API spend per page</span>
              <strong>
                {Object.entries(usage?.cost_per_page || {})
                  .map(
                    ([currency, amount]) =>
                      `${currency} ${Number(amount).toFixed(4)}`,
                  )
                  .join(" · ") || "0.00"}
              </strong>
              <small>
                {Object.entries(usage?.by_stage || {})
                  .map(
                    ([stage, totals]) =>
                      `${stage.replaceAll("_", " ")} ${Object.entries(totals)
                        .map(
                          ([currency, amount]) =>
                            `${currency} ${Number(amount).toFixed(4)}`,
                        )
                        .join(", ")}`,
                  )
                  .join(" · ") || "No billed stages"}
              </small>
            </div>
            <details className="usage-ledger">
              <summary>Call and run history</summary>
              {Object.entries(usage?.by_model || {}).map(([model, totals]) => (
                <p key={model}>
                  {model} ·{" "}
                  {Object.entries(totals)
                    .map(
                      ([currency, amount]) =>
                        `${currency} ${Number(amount).toFixed(4)}`,
                    )
                    .join(" · ")}
                </p>
              ))}
              {usage?.runs.map((run) => (
                <p key={run.id}>
                  {run.mode} · {run.profile_id} ·{" "}
                  {run.status.replaceAll("_", " ")} · {run.currency}{" "}
                  {run.spent_amount} · reserved {run.reserved_amount}
                  {` · ${(run.elapsed_seconds || 0).toFixed(1)}s elapsed including queue`}
                </p>
              ))}
              {usage?.calls.map((call) => (
                <article key={call.call_id}>
                  <strong>
                    {call.model_id} · {call.stage} · {call.status}
                  </strong>
                  <p>
                    {call.usage?.input_tokens ?? "?"} input ·{" "}
                    {call.usage?.cached_input_tokens ?? "?"} cached ·{" "}
                    {call.usage?.output_tokens ?? "?"} output · attempt{" "}
                    {call.retry_count + 1} · {call.latency_ms} ms
                    {call.usage?.reasoning_tokens != null &&
                      ` · ${call.usage.reasoning_tokens} reasoning (${call.usage.reasoning_accounting})`}
                  </p>
                  <small>
                    {call.cost?.known
                      ? `${call.cost.currency} ${call.cost.total_cost}`
                      : "Billing unresolved"}{" "}
                    · {call.usage_basis} ·{" "}
                    {call.metadata?.validation_outcome ||
                      (call.status === "failed"
                        ? call.error?.message
                        : "Validation pending")}
                  </small>
                </article>
              ))}
            </details>
            <div>
              <span>Repair API spend</span>
              <strong>
                {Object.entries(usage?.repair_cost || {})
                  .map(
                    ([currency, amount]) =>
                      `${currency} ${Number(amount).toFixed(4)}`,
                  )
                  .join(" · ") || "0.00"}
              </strong>
              <small>Extraction costs are recorded separately</small>
            </div>
            <div>
              <span>Run status</span>
              <strong>
                {job?.status.replaceAll("_", " ") || "Fixture ready"}
              </strong>
              <small>Local hardware and electricity costs excluded</small>
            </div>
          </div>
        )}
      </footer>
      {uploadOpen && (
        <UploadDialog
          extractionBackend={config?.extraction_backend}
          extractionModel={config?.extraction_model}
          extractionSetup={config?.extraction_setup}
          onClose={() => setUploadOpen(false)}
          onImported={(id) => {
            setUploadOpen(false);
            setView("corrected");
            setMode("model");
            refreshDocuments()
              .then(() => {
                if (id === documentId) return refreshReview(id);
                setDocumentId(id);
              })
              .catch((error) => setError(error.message));
          }}
        />
      )}
    </div>
  );
}
