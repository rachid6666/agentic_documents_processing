// Generated from src/agentic_doc_correction/contracts. Do not edit.
// Contract schema version: 1.0.0

export type ApplicationCacheInfo = {
  status: CacheStatus;
  cache_key_sha256: string | null;
  source_call_id: string | null;
};

export type AssetReference = {
  asset_id: string;
  uri: string;
  media_type: string | null;
  sha256: string | null;
  width_px: number | null;
  height_px: number | null;
  alt_text: string | null;
  resolved: boolean;
};

export type AssociateSectionNumberPayload = {
  edit_type: "associate_section_number";
  number_block_id: string;
  heading_block_id: string;
};

export type BillingStatus = "billed" | "included" | "local_zero_api_spend" | "application_cache_reuse" | "unknown";

export type BlockPart = {
  block_id: string;
  markdown: string;
  source_fragment_ids: Array<string>;
};

export type BlockType = "heading" | "paragraph" | "table" | "image" | "list" | "quote" | "code" | "unknown" | "page_furniture";

export type BoundingBox = {
  x0: number;
  y0: number;
  x1: number;
  y1: number;
};

export type CacheStatus = "not_applicable" | "miss" | "hit" | "unknown";

export type CorrectionProposal = {
  schema_version: "1.0.0";
  proposal_id: string;
  document_id: string;
  base_revision_id: string;
  prompt_id: string;
  prompt_version: string;
  prompt_sha256: string;
  model_call_ids: Array<string>;
  operations: Array<EditOperation>;
  unresolved_issues: Array<string>;
  created_at: string;
};

export type CostBasis = "actual" | "estimated" | "unknown" | "local_zero_api_spend" | "application_cache_reuse";

export type CostBreakdown = {
  known: boolean;
  basis: CostBasis;
  currency: string | null;
  input_cost: string | null;
  cached_input_cost: string | null;
  output_cost: string | null;
  reasoning_cost: string | null;
  total_cost: string | null;
  hardware_cost_treatment: HardwareCostTreatment;
  unknown_reason: string | null;
};

export type Document = {
  schema_version: "1.0.0";
  document_id: string;
  title: string;
  original_pdf_uri: string;
  original_pdf_sha256: string;
  created_at: string;
  current_revision_id: string | null;
  metadata: Record<string, unknown>;
};

export type DocumentBlock = {
  block_id: string;
  document_id: string;
  revision_id: string;
  order_index: number;
  block_type: BlockType;
  markdown: string;
  original_markdown: string | null;
  raw_line_start: number | null;
  raw_line_end: number | null;
  heading_level: number | null;
  source_fragments: Array<SourceFragment>;
  mapping_precision: MappingPrecision;
  unresolved_reason: string | null;
  content_sha256: string;
  image: AssetReference | null;
  metadata: Record<string, unknown>;
};

export type DocumentRevision = {
  schema_version: "1.0.0";
  revision_id: string;
  document_id: string;
  revision_number: number;
  parent_revision_id: string | null;
  status: DocumentRevisionStatus;
  artifact_uri: string;
  content_sha256: string;
  created_at: string;
  source_mapping_version: string;
  coordinate_convention: "pdf_top_left_v1";
  blocks: Array<DocumentBlock>;
  sections: Array<Section>;
  assets: Array<AssetReference>;
  validation_findings: Array<ValidationFinding>;
  applied_operation_ids: Array<string>;
  model_call_ids: Array<string>;
  processing: ProcessingSnapshot;
  metadata: Record<string, unknown>;
};

export type DocumentRevisionStatus = "extracted" | "corrected" | "reviewed";

export type DocumentSnapshot = {
  document: Document;
  revision: DocumentRevision;
};

export type EditOperation = {
  operation_version: "1.0.0";
  operation_id: string;
  proposed_operation_id: string | null;
  document_id: string;
  base_revision_id: string;
  result_revision_id: string | null;
  sequence: number;
  edit_type: EditType;
  payload: SetHeadingLevelPayload | MergeBlocksPayload | SplitBlockPayload | RemovePageFurniturePayload | MoveSectionPayload | RenumberSectionPayload | UpdateImageReferencePayload | ReplaceMarkdownPayload | NormalizeListPayload | AssociateSectionNumberPayload | MoveImagePayload;
  preconditions: OperationPreconditions;
  evidence: Array<EvidenceAnchor>;
  audit: OperationAudit | null;
  status: EditStatus;
  idempotency_key: string | null;
  created_at: string;
};

export type EditStatus = "proposed" | "applied" | "rejected" | "superseded";

export type EditType = "set_heading_level" | "merge_blocks" | "split_block" | "remove_page_furniture" | "move_section" | "renumber_section" | "update_image_reference" | "replace_markdown" | "normalize_list" | "associate_section_number" | "move_image";

export type EvidenceAnchor = {
  evidence_id: string;
  block_ids: Array<string>;
  section_ids: Array<string>;
  source_fragment_ids: Array<string>;
  excerpt: string | null;
  rationale: string;
};

export type FindingCategory = "structure" | "mapping" | "content" | "table" | "image" | "model" | "policy";

export type FindingStatus = "open" | "resolved" | "accepted_risk";

export type HardwareCostTreatment = "not_applicable" | "excluded";

export type MappingPrecision = "exact" | "approximate" | "section_only" | "page_only" | "unresolved";

export type MergeBlocksPayload = {
  edit_type: "merge_blocks";
  block_ids: Array<string>;
  retained_block_id: string;
  new_markdown: string;
  source_fragment_ids: Array<string>;
  content_fingerprint_before: string;
  content_fingerprint_after: string;
};

export type ModelCallRecord = {
  call_id: string;
  workflow_run_id: string;
  node_id: string;
  document_id: string;
  input_revision_id: string | null;
  output_revision_id: string | null;
  stage: ModelCallStage;
  provider: ProviderName;
  model_id: string;
  model_profile_id: string;
  processing: ProcessingSnapshot;
  endpoint_label: string;
  provider_request_id: string | null;
  started_at: string;
  completed_at: string | null;
  latency_ms: number | null;
  retry_count: number;
  repair_attempt_index: number;
  status: ModelCallStatus;
  usage_basis: UsageBasis;
  usage: TokenUsage;
  pricing: PricingSnapshot;
  cost: CostBreakdown;
  billing_status: BillingStatus;
  cache: ApplicationCacheInfo;
  error: ModelError | null;
  metadata: Record<string, unknown>;
};

export type ModelCallStage = "extraction" | "correction" | "evaluation" | "graphify";

export type ModelCallStatus = "pending" | "success" | "failed" | "cancelled";

export type ModelError = {
  code: string;
  message: string;
  retriable: boolean;
};

export type ModelPrice = {
  provider: ProviderName;
  model_id: string;
  status: PricingStatus;
  currency: string | null;
  effective_date: string | null;
  source: string | null;
  rates: RateCard | null;
  hardware_cost_treatment: HardwareCostTreatment;
  unknown_reason: string | null;
  variant_id: string;
  valid_from: string | null;
  valid_until: string | null;
};

export type MoveImagePayload = {
  edit_type: "move_image";
  block_id: string;
  anchor_block_id: string;
  position: "before" | "after";
};

export type MoveSectionPayload = {
  edit_type: "move_section";
  section_id: string;
  old_parent_section_id: string | null;
  new_parent_section_id: string | null;
  old_order_index: number;
  new_order_index: number;
};

export type NormalizeListPayload = {
  edit_type: "normalize_list";
  block_id: string;
  marker: "-";
};

export type NumberingBasis = "source" | "inferred" | "unresolved" | "not_applicable";

export type OperationAudit = {
  actor: string;
  rationale: string;
  created_at: string;
  evidence_ids: Array<string>;
};

export type OperationPreconditions = {
  expected_content_sha256: string;
  required_block_ids: Array<string>;
  required_section_ids: Array<string>;
  required_source_fragment_ids: Array<string>;
};

export type OriginalCoordinates = {
  provider: string;
  coordinate_system: string;
  unit: string;
  raw_bbox: Array<number>;
  raw_payload: Record<string, unknown>;
};

export type PageFrame = {
  width_pt: number;
  height_pt: number;
  crop_origin_x_pt: number;
  crop_origin_y_pt: number;
  pdf_user_unit: number;
  rotation_degrees: 0 | 90 | 180 | 270;
  origin: "top_left";
  unit: "pt";
};

export type PricingCatalog = {
  schema_version: "1.0.0";
  entries: Array<ModelPrice>;
  metadata: Record<string, unknown>;
};

export type PricingSnapshot = {
  pricing_catalog_version: string;
  provider: ProviderName;
  model_id: string;
  status: PricingStatus;
  currency: string | null;
  effective_date: string | null;
  source: string | null;
  input_per_million: string | null;
  cached_input_per_million: string | null;
  output_per_million: string | null;
  reasoning_per_million: string | null;
  per_page: string | null;
  variant_id: string;
  valid_from: string | null;
  valid_until: string | null;
  hardware_cost_treatment: HardwareCostTreatment;
  unknown_reason: string | null;
};

export type PricingStatus = "known" | "local_zero_api_spend" | "unknown";

export type ProcessingSnapshot = {
  pipeline_version: string;
  config_version: string;
  provider: ProviderName;
  model_id: string;
  model_profile_id: string;
  data_classification: "public" | "internal" | "confidential";
  data_residency: "local" | "eu" | "public_only" | "unspecified";
  prompt_id: string | null;
  prompt_version: string | null;
  prompt_sha256: string | null;
  parameters: Record<string, unknown>;
  source_mapping_version: string;
  created_with: string;
};

export type ProviderName = "openai" | "deepseek" | "ollama" | "mistral" | "other";

export type RateCard = {
  input_per_million: string;
  cached_input_per_million: string | null;
  output_per_million: string;
  reasoning_per_million: string | null;
  per_page: string | null;
};

export type ReasoningTokenAccounting = "included_in_output" | "separate" | "not_reported";

export type RemovePageFurniturePayload = {
  edit_type: "remove_page_furniture";
  block_ids: Array<string>;
  reason_code: "header" | "footer" | "mixed_page_furniture";
};

export type RenumberSectionPayload = {
  edit_type: "renumber_section";
  section_id: string;
  old_label: string;
  new_label: string;
  rationale: string;
};

export type ReplaceMarkdownPayload = {
  edit_type: "replace_markdown";
  block_id: string;
  new_markdown: string;
  source_fragment_ids: Array<string>;
  content_fingerprint_before: string;
  content_fingerprint_after: string;
};

export type Section = {
  section_id: string;
  document_id: string;
  revision_id: string;
  title: string;
  level: number;
  parent_section_id: string | null;
  order_index: number;
  block_ids: Array<string>;
  heading_block_id: string;
  numbering_label: string | null;
  original_number: string | null;
  child_section_ids: Array<string>;
  source_page_start: number | null;
  source_page_end: number | null;
  numbering_basis: NumberingBasis;
  mapping_precision: MappingPrecision;
  unresolved_reason: string | null;
};

export type SetHeadingLevelPayload = {
  edit_type: "set_heading_level";
  block_id: string;
  old_level: number | null;
  new_level: number;
};

export type Severity = "info" | "warning" | "error";

export type SourceFragment = {
  fragment_id: string;
  document_id: string;
  page_index: number;
  printed_page_label: string | null;
  page_frame: PageFrame;
  bbox: BoundingBox | null;
  mapping_precision: MappingPrecision;
  unresolved_reason: string | null;
  source_block_id: string | null;
  text_excerpt: string | null;
  original_coordinates: OriginalCoordinates | null;
  alignment_method: string | null;
  original_text_start: number | null;
  original_text_end: number | null;
  line_start: number | null;
  line_end: number | null;
  metadata: Record<string, unknown>;
};

export type SplitBlockPayload = {
  edit_type: "split_block";
  block_id: string;
  parts: Array<BlockPart>;
  content_fingerprint_before: string;
  content_fingerprint_after: string;
};

export type TokenUsage = {
  input_tokens: number | null;
  cached_input_tokens: number | null;
  uncached_input_tokens: number | null;
  output_tokens: number | null;
  reasoning_tokens: number | null;
  reasoning_accounting: ReasoningTokenAccounting;
  provider_raw_usage: Record<string, unknown>;
};

export type UpdateImageReferencePayload = {
  edit_type: "update_image_reference";
  block_id: string;
  old_uri: string;
  new_uri: string;
  new_asset_id: string | null;
  alt_text: string | null;
};

export type UsageBasis = "actual" | "estimated" | "partial" | "unavailable" | "application_cache_reuse";

export type ValidationFinding = {
  finding_id: string;
  document_id: string;
  revision_id: string;
  code: string;
  category: FindingCategory;
  severity: Severity;
  status: FindingStatus;
  message: string;
  evidence: Array<EvidenceAnchor>;
  validator_version: string;
  created_at: string;
  resolution: string | null;
};
