import type {
  DocumentBlock,
  DocumentSnapshot,
  EditOperation,
  ModelCallRecord,
  SourceFragment,
} from "../schemas/generated/frontend-contracts";

// Compile-time checks for the serialized review contract.
export function selectedSources(snapshot: DocumentSnapshot, blockId: string): SourceFragment[] {
  const block: DocumentBlock | undefined = snapshot.revision.blocks.find(
    (candidate) => candidate.block_id === blockId,
  );
  return block?.source_fragments ?? [];
}

export function plannedHeading(operation: EditOperation): number | null {
  return operation.payload.edit_type === "set_heading_level"
    ? operation.payload.new_level
    : null;
}

export function serializedCost(record: ModelCallRecord): string | null {
  return record.cost.total_cost;
}
