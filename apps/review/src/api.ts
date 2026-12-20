import type {
  DocumentBlock,
  ProcessingSnapshot,
  Section,
  SourceFragment,
  ValidationFinding,
} from "../../../schemas/generated/frontend-contracts";

export type DocumentSummary = {
  id: string;
  title: string;
  page_count: number;
  fixture: boolean;
  classification: string;
  revision_id: string;
  created_at: string;
};
export type Structure = {
  document_id: string;
  title: string;
  revision_id: string;
  raw_revision_id: string;
  fixture: boolean;
  page_count: number;
  sections: Section[];
  block_count: number;
  findings: ValidationFinding[];
  warnings: string[];
  processing: ProcessingSnapshot;
};
export type SectionView = {
  revision_id: string;
  section: Section | null;
  blocks: DocumentBlock[];
  total: number;
  offset: number;
};
export type Run = {
  id: string;
  document_id: string;
  profile_id: string;
  mode: string;
  status: string;
  stage: string;
  progress: number;
  error: string | null;
  error_kind: string | null;
  spent_amount: string;
  reserved_amount: string;
  currency: string;
  call_count: number;
  elapsed_seconds: number;
};
export type Usage = {
  runs: Run[];
  calls: Array<Record<string, any>>;
  totals: Record<string, string>;
  by_stage: Record<string, Record<string, string>>;
  by_model: Record<string, Record<string, string>>;
  repair_cost: Record<string, string>;
  unknown_cost_calls: number;
  cost_per_page: Record<string, string>;
  latency_ms: number;
};
export type Config = {
  profiles: Array<{
    id: string;
    name: string;
    provider: string;
    model: string;
    residency: string;
  }>;
  default_profile: string;
  extraction_model: string;
  extraction_backend: "docling" | "mistral";
  extraction_setup: {
    ready: boolean;
    issues: string[];
  };
};

export function authHeaders(): Record<string, string> {
  const token = sessionStorage.getItem("review-access-token");
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export async function api<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const response = await fetch(`/api${path}`, {
    ...options,
    headers: { ...authHeaders(), ...options.headers },
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}));
    throw new Error(
      typeof payload.detail === "string"
        ? payload.detail
        : `Request failed (${response.status})`,
    );
  }
  return response.json();
}

export async function download(path: string, filename: string): Promise<void> {
  const response = await fetch(`/api${path}`, { headers: authHeaders() });
  if (!response.ok) throw new Error("The export is unavailable.");
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export type { DocumentBlock, Section, SourceFragment };
