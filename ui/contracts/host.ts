/** Additive host API, separate from the portable provider declaration. */
import type { PresentationEnvelope, SemanticView } from "./generated.js";

export type ResourceSource = "provider" | "history" | "journal" | "execution" | "archive" | "record";
export type ListingSource = "workspace" | "archive" | "record";
export interface ResourceScope {
  source: ResourceSource;
  namespace: string;
  key: string;
  profile: string;
  id: string;
  legacy_id: string;
}
export interface ResourceRow extends ResourceScope {
  title: string;
  status: string;
  kind: string;
  last: string;
  legacy: Record<string, unknown>;
  trials?: ResourceRow[];
  parent?: string;
  loop?: number;
  step?: number;
}
export interface ResourceListing {
  runs: ResourceRow[];
  alerts: string[];
  next_cursor?: string | null;
}
export interface StepSummary {
  title: string;
  status: string;
  stage: string;
  date: string;
}
export interface WorkflowSelection {
  loop: number | null;
  step: number | null;
  explicit: boolean;
  kind?: "workflow" | "record_sections";
  loops: { title: string; steps: StepSummary[] }[];
}
export interface PresentationIssue { path: string; message: string }
export interface UnavailableSection { id: string | null; reason: string }
export interface ResourceRequest {
  scope: ResourceScope;
  view: SemanticView;
  loop?: number;
  step?: number;
}
export interface ResourceLink {
  ref: string;
  kind: "stage" | "resource";
  scope: ResourceScope;
  loop?: number;
  step?: number;
}
export interface ResourceLink {
  ref: string;
  kind: "stage" | "resource";
  scope: ResourceScope;
  loop?: number;
  step?: number;
}
export interface ResourceResponse {
  scope: ResourceScope;
  presentation: PresentationEnvelope;
  revision: string;
  issues: PresentationIssue[];
  unavailable_sections: UnavailableSection[];
  fallback: boolean;
  native_attempted: boolean;
  selection: WorkflowSelection;
  legacy_link: string;
  links: ResourceLink[];
  original_evidence_available: boolean;
}
export interface OriginalResponse { scope: ResourceScope; detail: Record<string, unknown> }
