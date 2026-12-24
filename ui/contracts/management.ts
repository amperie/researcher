/** Framework-owned existing REST operations. Not part of plugin presentation contracts. */
export type JsonMap = Record<string, unknown>;

export interface SnippetEdit {
  title: string;
  body: string;
  selected: boolean;
}
export interface HandoffEdit {
  record_id: string;
  title: string;
  launch_direction: string;
  suggested_direction: string;
  rationale: string;
  user_notes: string;
  snippets: SnippetEdit[];
}
export interface SeedEdit {
  record_id: string;
  title: string;
  research_direction: string;
  proposal_template: JsonMap;
  planning_notes: string;
  snippets: SnippetEdit[];
}
export interface RecordBundle {
  profile_name: string;
  run: JsonMap & { record: JsonMap; summary: JsonMap };
  backend: JsonMap;
}
export interface HandoffSaveResult {
  handoff: JsonMap;
  saved_handoffs: JsonMap[];
}
export interface SeedSaveResult {
  proposal_seed: JsonMap;
  saved_proposal_seeds: JsonMap[];
  draft?: JsonMap;
}
export interface ArchiveAnswer {
  answer: string;
  sources: { loop: number; step: number; title: string }[];
}
export interface DeviceInventory {
  devices: JsonMap[];
}
export interface OrphanCounts {
  orphan_chroma_records: number;
  orphan_neo4j_records: number;
  orphan_artifact_metadata_records: number;
  orphan_artifact_storage_objects: number;
}
export interface DeletedCounts {
  chroma_records: number;
  neo4j_records: number;
  artifact_metadata_records: number;
  artifact_storage_objects: number;
}
export interface OrphanScan {
  mode: "scan";
  totals: JsonMap & OrphanCounts;
  profiles: JsonMap[];
  errors: unknown[];
}
export interface OrphanDeletion {
  mode: "delete";
  totals: JsonMap & OrphanCounts;
  deleted: JsonMap & DeletedCounts;
  profiles: JsonMap[];
  errors: unknown[];
}
