import { useEffect, useRef, useState } from "react";
import { Upload, X } from "lucide-react";
import { api, type Config } from "./api";

export default function UploadDialog({
  extractionBackend,
  extractionModel,
  extractionSetup,
  onClose,
  onImported,
}: {
  extractionBackend?: Config["extraction_backend"];
  extractionModel?: string;
  extractionSetup?: Config["extraction_setup"];
  onClose(): void;
  onImported(id: string): void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [hasMarkdown, setHasMarkdown] = useState(false);
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  return (
    <dialog ref={dialog} className="upload-dialog" onCancel={onClose}>
      <form
        onSubmit={async (event) => {
          event.preventDefault();
          setBusy(true);
          setError("");
          try {
            const form = new FormData(event.currentTarget);
            for (const field of ["markdown", "metadata", "assets"]) {
              const file = form.get(field);
              if (file instanceof File && !file.size) form.delete(field);
            }
            const pdf = form.get("pdf");
            if (!String(form.get("title") || "").trim() && pdf instanceof File)
              form.set("title", pdf.name.replace(/\.[^/.]+$/, ""));
            form.set("extract_markdown", String(!form.has("markdown")));
            const result = await api<{ id: string }>("/documents", {
              method: "POST",
              body: form,
            });
            onImported(result.id);
          } catch (error) {
            setError(String(error instanceof Error ? error.message : error));
          } finally {
            setBusy(false);
          }
        }}
      >
        <div className="dialog-heading">
          <div>
            <span className="eyebrow">Add to workspace</span>
            <h2>Import a contract</h2>
          </div>
          <button
            type="button"
            className="icon-button"
            aria-label="Close import"
            onClick={onClose}
          >
            <X size={20} />
          </button>
        </div>
        <p>
          Upload the original PDF.{" "}
          {extractionModel || "The configured extractor"} creates its Markdown
          extraction in the background, ready for correction and source review.
        </p>
        <label>
          Document title <small>Optional · uses the PDF filename</small>
          <input
            name="title"
            placeholder="Infrastructure services agreement"
            maxLength={300}
          />
        </label>
        <label className="file-picker">
          <Upload size={20} />
          <span>
            Original PDF <small>Required · up to 50 MB</small>
          </span>
          <input type="file" name="pdf" accept="application/pdf" required />
        </label>
        <details>
          <summary>Import an existing extraction (optional)</summary>
          <label>
            Raw Markdown
            <input
              type="file"
              name="markdown"
              accept=".md,.markdown,.txt"
              onChange={(event) =>
                setHasMarkdown(Boolean(event.target.files?.[0]?.size))
              }
            />
          </label>
          <div className="form-columns">
            <label>
              Source metadata <small>Optional JSON</small>
              <input type="file" name="metadata" accept=".json" />
            </label>
            <label>
              Image assets <small>Optional ZIP</small>
              <input type="file" name="assets" accept=".zip" />
            </label>
          </div>
        </details>
        <label>
          Document classification
          <select name="classification" defaultValue="public">
            <option value="public">Public</option>
            <option value="internal">Internal</option>
            <option value="confidential">Confidential</option>
          </select>
        </label>
        {extractionBackend && (
          <p className="form-hint">
            {extractionBackend === "docling"
              ? "Docling performs PDF extraction locally."
              : "Mistral performs PDF extraction through its hosted API."}
          </p>
        )}
        {!hasMarkdown && extractionSetup && !extractionSetup.ready && (
          <div className="setup-notice" role="status">
            <strong>Extraction setup required</strong>
            <ul>
              {extractionSetup.issues.map((issue) => (
                <li key={issue}>{issue}</li>
              ))}
            </ul>
            <p>
              You can upload the PDF now. Configure the backend, restart the API
              and worker, then use Resume run to generate Markdown.
            </p>
          </div>
        )}
        {error && (
          <p className="error-message" role="alert">
            {error}
          </p>
        )}
        <div className="dialog-actions">
          <button type="button" className="button secondary" onClick={onClose}>
            Cancel
          </button>
          <button className="button primary" disabled={busy}>
            {busy
              ? "Uploading…"
              : hasMarkdown
                ? "Import document"
                : "Upload and extract"}
          </button>
        </div>
      </form>
    </dialog>
  );
}
