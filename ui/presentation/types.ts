import type { SemanticAction, SemanticEvidenceItem, SemanticModel, SemanticResourceItem, SemanticSection } from "../contracts/generated.js";

/** Shell-owned events. No URLs, raw handles, provider execution or I/O. */
export interface RenderContext {
  openEvidence(ref: string, label: string, kind?: string): void;
  canNavigate(ref: string): boolean;
  navigateRef(ref: string): void;
  canDispatch(action: SemanticAction): boolean;
  dispatchAction(action: SemanticAction, input?: Record<string, unknown>): void | Promise<void>;
}

export interface PlanIssue { id: string | null; reason: string }
export interface PlanSection {
  section: SemanticSection;
  model: SemanticModel;
}
export type DeclaredItem =
  | { type: "evidence"; item: SemanticEvidenceItem }
  | { type: "resource"; item: SemanticResourceItem };
export interface RenderPlan {
  fallback: boolean;
  sections: readonly PlanSection[];
  items: ReadonlyMap<string, DeclaredItem>;
  actions: ReadonlyMap<string, SemanticAction>;
  issues: readonly PlanIssue[];
}
export interface ComponentContext {
  plan: RenderPlan;
  callbacks: RenderContext;
  domId: string;
  mode: NonNullable<NonNullable<SemanticSection["options"]>["mode"]>;
}
