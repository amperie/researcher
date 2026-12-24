(()=>{

    const state = {
      runs: [],
      selected: null,
      detail: null,
      handoffForm: null,
      handoffRecordId: "",
      proposalSeedForm: null,
      proposalSeedRecordId: "",
    };

    const emptyStateEl = document.getElementById("emptyState");
    const runViewEl = document.getElementById("runView");
    const diagnosticsPanelEl = document.getElementById("diagnosticsPanel");
    const diagnosticsJsonEl = document.getElementById("diagnosticsJson");
    const orphanSummaryEl = document.getElementById("orphanSummary");
    const orphanJsonEl = document.getElementById("orphanJson");
    const deleteOrphansEl = document.getElementById("deleteOrphans");
    const handoffStatusEl = document.getElementById("handoffStatus");
    const proposalSeedStatusEl = document.getElementById("proposalSeedStatus");

    state.orphanScan = null;

    function handle(id, action, status) {
      const button = document.getElementById(id);
      button.addEventListener("click", async () => {
        const selected = state.selected;
        button.disabled = true;
        try {
          await action();
        } catch {
          if (selected === state.selected || status === orphanSummaryEl || id === "loadDiagnostics") {
            status.textContent = "Request failed. Check the connection and try again.";
            if (id === "loadDiagnostics") diagnosticsPanelEl.style.display = "";
          }
        } finally {
          button.disabled = false;
        }
      });
    }

    async function loadDiagnostics() {
      const response = await fetch("/api/diagnostics");
      if (!response.ok) throw Error("Diagnostics failed");
      const data = await response.json();
      diagnosticsJsonEl.textContent = JSON.stringify(data, null, 2);
      diagnosticsPanelEl.style.display = "";
    }

    async function scanOrphans() {
      orphanSummaryEl.textContent = "Scanning backend projections and artifact storage...";
      orphanJsonEl.textContent = "";
      deleteOrphansEl.disabled = true;
      state.orphanScan = null;
      const response = await fetch("/api/admin/orphans/scan", { method: "POST" });
      if (!response.ok) throw Error("Scan failed");
      const data = await response.json();
      if (!data.totals) throw Error("Missing totals");
      state.orphanScan = data;
      orphanJsonEl.textContent = JSON.stringify(data, null, 2);
      const totals = data.totals || {};
      if ((data.errors || []).length || (data.profiles || []).some(profile => profile.complete === false)) {
        orphanSummaryEl.textContent = "Scan incomplete. Some authoritative evidence could not be checked; orphan counts are not conclusive. Resolve the reported errors and scan again before deleting.";
        return;
      }
      orphanSummaryEl.textContent = `Found ${totals.orphan_chroma_records || 0} Chroma, ${totals.orphan_neo4j_records || 0} Neo4j, ${totals.orphan_artifact_metadata_records || 0} artifact metadata, and ${totals.orphan_artifact_storage_objects || 0} artifact storage orphans across ${(data.profiles || []).length} profile(s).`;
      deleteOrphansEl.disabled = !hasOrphans(totals);
    }

    async function deleteOrphans() {
      if(!confirm("Rescan and delete currently orphaned storage entries? Stop writers before proceeding. This cannot be undone."))return;
      orphanSummaryEl.textContent = "Deleting orphaned backend state...";
      deleteOrphansEl.disabled = true;
      const response = await fetch("/api/admin/orphans/delete", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ confirm: true }),
      });
      if (!response.ok) throw Error("Delete failed");
      const data = await response.json();
      orphanJsonEl.textContent = JSON.stringify(data, null, 2);
      const deleted = data.deleted || {};
      const errors = data.errors || [];
      orphanSummaryEl.textContent = `Deleted ${deleted.chroma_records || 0} Chroma, ${deleted.neo4j_records || 0} Neo4j, ${deleted.artifact_metadata_records || 0} artifact metadata, and ${deleted.artifact_storage_objects || 0} artifact storage orphans.${errors.length ? ` Errors: ${errors.length}.` : ""}`;
      state.orphanScan = null;
    }

    async function selectRun(run) {
      state.selected = run;
      state.handoffForm = null;
      state.handoffRecordId = "";
      state.proposalSeedForm = null;
      state.proposalSeedRecordId = "";

      const response = await fetch(`/api/runs/${encodeURIComponent(run.profile_name)}/${encodeURIComponent(run.record_id)}`);
      if (!response.ok) throw Error("Saved record unavailable");
      const detail=await response.json();
      if (state.selected!==run) return;
      state.detail=detail;
      renderRunDetail();
      return detail;
    }

    function renderRunDetail() {
      document.querySelector('.tab[data-tab="summary"]')?.click()
      if (!state.detail) return;
      emptyStateEl.style.display = "none";
      runViewEl.style.display = "";

      const summary = state.detail.run.summary;
      const record = state.detail.run.record;
      document.getElementById("runTitle").textContent = summary.proposal_name || record.title || record.record_id;
      document.getElementById("runTitle").insertAdjacentHTML("afterbegin", objectIcon("Record"));
      document.getElementById("runSubtitle").textContent = `${state.detail.profile_name} · ${summary.experiment_id || record.record_id} · ${summary.created_at || ""}`;
      document.getElementById("runChips").innerHTML = [
        ...Object.entries(summary.display_fields || {}).map(([k,v])=>chip(k+" · "+v)),
        chip(summary.assessment || "unassessed"),
        chip(`${summary.primary_metric_name || "metric"}=${summary.primary_metric_value ?? "n/a"}`),
      ].join("");

      document.getElementById("summaryGrid").innerHTML = [
        metaItem(
          "MLflow Run",
          summary.mlflow_ui_url
            ? `<a href="${linkUrl(summary.mlflow_ui_url)}" target="_blank" rel="noreferrer">${escapeHtml(summary.mlflow_run_id || "Open Run")}</a>`
            : (summary.mlflow_run_id || "n/a"),
        ),
        metaItem("Experiment ID", summary.experiment_id || "n/a"),
        metaItem("Hypothesis Supported", String(summary.hypothesis_supported)),
        metaItem("Created At", summary.created_at || "n/a"),
      ].join("");
      document.getElementById("textPanels").innerHTML = renderTextPanels(state.detail.run);

      const related = state.detail.backend.mongo.related_records || [];
      document.getElementById("relatedRecords").innerHTML = related.length
        ? related.map((record) => `
            <div class="record">
              <div><strong>${escapeHtml(record.kind || record.object_type || record.record_id)}</strong></div>
              <div>${escapeHtml(record.title || "")}</div>
              <div class="muted">${escapeHtml(record.record_id || "")}</div>
            </div>
          `).join("")
        : '<div class="muted">No related records found.</div>';

      const artifacts = state.detail.backend.mongo.artifacts || [];
      document.getElementById("artifactList").innerHTML = artifacts.length
        ? artifacts.map((artifact) => `
            <div class="artifact">
              <div><strong>${escapeHtml(artifact.artifact_type || "artifact")}</strong></div>
              <p>${escapeHtml(artifact.description || explain(artifact.artifact_type || "artifact"))}</p>
              <div class="muted">${escapeHtml(artifact.file_name || artifact.artifact_id || "")}</div>
              <div class="muted">backend=${escapeHtml(artifact.storage_backend || "")}</div>
              <div class="muted">bucket=${escapeHtml(artifact.storage_bucket || "")}</div>
              <div class="muted">key=${escapeHtml(artifact.storage_key || "")}</div>
              ${artifact.uri ? `<div><a href="${linkUrl(artifact.uri)}" target="_blank" rel="noreferrer">Open Artifact</a></div>` : ""}
            </div>
          `).join("")
        : '<div class="muted">No artifact references found for this run.</div>';

      const mlflow = state.detail.backend.mlflow || {};
      const family = state.detail.run.family || { runs: [], graph: { nodes: [], edges: [] } };
      const backendOverview = [
        metaItem("Mongo Memory Record", record.record_id || "n/a"),
        metaItem("Related Mongo Records", String((state.detail.backend.mongo.related_records || []).length)),
        metaItem("Chroma Entry", state.detail.backend.chroma.record ? "present" : "missing"),
        metaItem("Neo4j Graph", state.detail.backend.neo4j.backend_enabled ? "enabled" : "disabled"),
        metaItem("Artifact Refs", String((state.detail.backend.mongo.artifacts || []).length)),
        metaItem("MLflow UI", mlflow.ui_url ? `<a href="${linkUrl(mlflow.ui_url)}" target="_blank" rel="noreferrer">Open Run</a>` : "n/a"),
      ];
      document.getElementById("backendOverview").innerHTML = backendOverview.join("");

      document.getElementById("familyOverview").innerHTML = family.family_id
        ? [
            metaItem("Family ID", family.family_id),
            metaItem("Root Direction", family.root_research_direction || "n/a"),
            metaItem("Runs", String((family.runs || []).length)),
          ].join("")
        : '<div class="muted">This run does not have a persisted family id.</div>';
      document.getElementById("familyRunList").innerHTML = (family.runs || []).length
        ? family.runs.map((run) => `
            <div class="record">
              <div><strong>${escapeHtml(run.proposal_name || run.title || run.record_id)}</strong></div>
              <div class="muted">${escapeHtml(run.created_at || "")}</div>
              <div class="muted">${escapeHtml(run.research_direction || "")}</div>
              <div class="chips" style="margin-top:8px">
                ${chip(run.assessment || "unassessed")}
                ${chip(metricText(run))}
                ${run.source_next_step_title ? chip(`from: ${run.source_next_step_title}`) : ""}
                ${run.record_id === record.record_id ? chip("selected") : ""}
              </div>
              ${run.mlflow_ui_url ? `<div style="margin-top:8px"><a href="${linkUrl(run.mlflow_ui_url)}" target="_blank" rel="noreferrer">Open MLflow Run</a></div>` : ""}
            </div>
          `).join("")
        : '<div class="muted">No family runs found.</div>';

      renderGraphInto("graphSvg", "graphNodes", "graphEdges", state.detail.backend.neo4j || { nodes: [], edges: [] });
      renderGraphInto("familyGraphSvg", "familyGraphNodes", "familyGraphEdges", family.graph || { nodes: [], edges: [] });

      document.getElementById("jsonRunRecord").textContent = JSON.stringify(record, null, 2);
      document.getElementById("jsonRelatedRecords").textContent = JSON.stringify(related, null, 2);
      document.getElementById("jsonChroma").textContent = JSON.stringify(state.detail.backend.chroma, null, 2);
      document.getElementById("jsonMlflow").textContent = JSON.stringify(mlflow, null, 2);
      renderHandoffComposer();
      renderProposalSeedComposer();
    }

    function renderTextPanels(run) {
      const panels = run.text_panels || [];
      if (!panels.length) return "";
      return panels.map((panel) => renderTextPanel(panel, run)).join("");
    }

    function renderTextPanel(panel, run) {
      if ((panel.title || "") === "Proposed Next Steps") {
        return renderProposedNextStepsPanel(panel, run.next_steps || []);
      }
      return `
        <details class="accordion">
          <summary>${escapeHtml(panel.title || "Details")}</summary>
          <pre>${escapeHtml(panel.body || "")}</pre>
        </details>
      `;
    }

    function renderProposedNextStepsPanel(panel, nextSteps) {
      const body = (panel.body || "").trim();
      const content = nextSteps.length
        ? `
            <div class="proposed-step-list">
              ${nextSteps.map((step, index) => `
                <div class="proposed-step">
                  <div class="proposed-step-head">
                    <div>
                      <strong>${escapeHtml(step.title || `Proposed Step ${index + 1}`)}</strong>
                      <div class="muted">${escapeHtml(step.record_id || "")}</div>
                    </div>
                    ${step.copy_command ? `<button class="secondary" data-copy-next-step-command="${escapeAttr(step.record_id || "")}">Copy CLI Command</button>` : ""}
                  </div>
                  <div class="chips">
                    ${step.priority ? chip(`priority: ${step.priority}`) : ""}
                    ${step.research_direction ? chip(`from: ${step.research_direction}`) : ""}
                  </div>
                  ${step.suggested_direction ? `<div><strong>Suggested Direction:</strong> ${escapeHtml(step.suggested_direction)}</div>` : ""}
                  ${step.rationale ? `<div><strong>Rationale:</strong> ${escapeHtml(step.rationale)}</div>` : ""}
                </div>
              `).join("")}
            </div>
          `
        : `<pre>${escapeHtml(body)}</pre>`;
      return `
        <details class="accordion">
          <summary>${escapeHtml(panel.title || "Details")}</summary>
          ${content}
        </details>
      `;
    }

    function renderHandoffComposer() {
      const handoff = (state.detail && state.detail.run && state.detail.run.handoff) || { draft: { snippets: [] }, saved: [] };
      if (!state.handoffForm) {
        state.handoffForm = normalizeHandoffForm((handoff.saved && handoff.saved[0]) || handoff.draft || {});
        state.handoffRecordId = state.handoffForm.record_id || "";
      }
      const form = state.handoffForm;
      document.getElementById("handoffTitle").value = form.title || "";
      document.getElementById("handoffLaunchDirection").value = form.launch_direction || "";
      document.getElementById("handoffSuggestedDirection").value = form.suggested_direction || "";
      document.getElementById("handoffRationale").value = form.rationale || "";
      document.getElementById("handoffUserNotes").value = form.user_notes || "";
      document.getElementById("handoffCommand").value = form.copy_command || "";

      const snippetListEl = document.getElementById("handoffSnippetList");
      snippetListEl.innerHTML = (form.snippets || []).length
        ? form.snippets.map((snippet, index) => `
            <div class="snippet-item">
              <div class="snippet-head">
                <label>
                  <input type="checkbox" data-snippet-checkbox="${index}" ${snippet.selected ? "checked" : ""}>
                  <span>${escapeHtml(snippet.title || `Snippet ${index + 1}`)}</span>
                </label>
              </div>
              <textarea data-snippet-body="${index}">${escapeHtml(snippet.body || "")}</textarea>
            </div>
          `).join("")
        : '<div class="muted">No snippets available for this run.</div>';

      document.querySelectorAll("[data-snippet-checkbox]").forEach((el) => {
        el.addEventListener("input", updateHandoffPreview);
      });
      document.querySelectorAll("[data-snippet-body]").forEach((el) => {
        el.addEventListener("input", updateHandoffPreview);
      });
      [
        "handoffTitle",
        "handoffLaunchDirection",
        "handoffSuggestedDirection",
        "handoffRationale",
        "handoffUserNotes",
      ].forEach((id) => {
        document.getElementById(id).oninput = updateHandoffPreview;
      });

      const savedListEl = document.getElementById("savedHandoffList");
      savedListEl.innerHTML = (handoff.saved || []).length
        ? handoff.saved.map((item) => `
            <div class="record">
              <div><strong>${escapeHtml(item.title || item.record_id)}</strong></div>
              <div class="muted">${escapeHtml(item.launch_direction || "")}</div>
              <div class="muted">${escapeHtml(item.updated_at || "")}</div>
              <div class="saved-handoff-actions">
                <button class="secondary" data-load-handoff="${escapeAttr(item.record_id)}">Load</button>
                <button class="secondary" data-copy-saved-command="${escapeAttr(item.record_id)}">Copy CLI Command</button>
              </div>
            </div>
          `).join("")
        : '<div class="muted">No saved handoffs yet.</div>';
      document.querySelectorAll("[data-load-handoff]").forEach((el) => {
        el.addEventListener("click", () => loadSavedHandoff(el.dataset.loadHandoff));
      });
      document.querySelectorAll("[data-copy-saved-command]").forEach((el) => {
        el.addEventListener("click", async () => {
          const item = findSavedHandoff(el.dataset.copySavedCommand);
          if (!item || !item.copy_command) {
            handoffStatusEl.textContent = "No saved CLI command is available for that handoff.";
            return;
          }
          await copyTextToClipboard(item.copy_command);
          handoffStatusEl.textContent = "Saved handoff CLI command copied.";
        });
      });

      updateHandoffPreview();
    }

    function normalizeHandoffForm(value) {
      return {
        record_id: value.record_id || "",
        title: value.title || "",
        launch_direction: value.launch_direction || value.suggested_direction || "",
        suggested_direction: value.suggested_direction || value.launch_direction || "",
        rationale: value.rationale || "",
        user_notes: value.user_notes || "",
        snippets: Array.isArray(value.snippets) ? value.snippets.map((snippet) => ({
          title: snippet.title || "",
          body: snippet.body || "",
          selected: snippet.selected !== false,
        })) : [],
        copy_command: value.copy_command || "",
      };
    }

    function readHandoffForm() {
      const snippets = (state.handoffForm && state.handoffForm.snippets || []).map((snippet, index) => ({
        title: snippet.title || "",
        body: document.querySelector(`[data-snippet-body="${index}"]`)?.value || "",
        selected: Boolean(document.querySelector(`[data-snippet-checkbox="${index}"]`)?.checked),
      }));
      return {
        record_id: state.handoffRecordId || "",
        title: document.getElementById("handoffTitle").value.trim(),
        launch_direction: document.getElementById("handoffLaunchDirection").value.trim(),
        suggested_direction: document.getElementById("handoffSuggestedDirection").value.trim(),
        rationale: document.getElementById("handoffRationale").value.trim(),
        user_notes: document.getElementById("handoffUserNotes").value.trim(),
        snippets,
      };
    }

    function buildPromptPreview(form) {
      const parts = [];
      if (form.title) parts.push(`Title: ${form.title}`);
      if (form.launch_direction || form.suggested_direction) {
        parts.push(`Next direction: ${form.launch_direction || form.suggested_direction}`);
      }
      if (form.rationale) parts.push(`Why this is worth pursuing: ${form.rationale}`);
      if (form.user_notes) parts.push(`User notes: ${form.user_notes}`);
      const selected = (form.snippets || []).filter((snippet) => snippet.selected && snippet.body);
      if (selected.length) {
        parts.push("Source context:");
        for (const snippet of selected) {
          parts.push(`[${snippet.title}]\n${snippet.body}`);
        }
      }
      return parts.join("\n\n").trim();
    }

    function updateHandoffPreview() {
      const form = readHandoffForm();
      state.handoffForm = {
        ...form,
        copy_command: state.handoffForm && state.handoffForm.copy_command ? state.handoffForm.copy_command : "",
      };
      document.getElementById("handoffPromptPreview").textContent = buildPromptPreview(form);
      document.getElementById("handoffCommand").value = state.handoffForm.copy_command || "";
    }

    async function saveHandoff() {
      const selected = state.selected;
      if (!selected) return;
      const payload = readHandoffForm();
      handoffStatusEl.textContent = "Saving handoff...";
      const response = await fetch(`/api/runs/${encodeURIComponent(state.selected.profile_name)}/${encodeURIComponent(state.selected.record_id)}/handoffs`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await response.json();
      if (selected !== state.selected) return;
      if (!response.ok) {
        handoffStatusEl.textContent = data.detail || "Failed to save handoff.";
        return;
      }
      state.detail.run.handoff.saved = data.saved_handoffs || [];
      state.handoffForm = normalizeHandoffForm(data.handoff || {});
      state.handoffRecordId = state.handoffForm.record_id || "";
      handoffStatusEl.textContent = `Saved handoff ${state.handoffRecordId}.`;
      renderHandoffComposer();
    }

    async function copyHandoffPrompt() {
      const preview = document.getElementById("handoffPromptPreview").textContent || "";
      if (!preview.trim()) {
        handoffStatusEl.textContent = "There is no prompt text to copy.";
        return;
      }
      await copyTextToClipboard(preview);
      handoffStatusEl.textContent = "Prompt preview copied.";
    }

    async function copyHandoffCommand() {
      const command = document.getElementById("handoffCommand").value || "";
      if (!command.trim()) {
        handoffStatusEl.textContent = "Save the handoff first to get a stable CLI command.";
        return;
      }
      await copyTextToClipboard(command);
      handoffStatusEl.textContent = "CLI command copied.";
    }

    function loadSavedHandoff(recordId) {
      const item = findSavedHandoff(recordId);
      if (!item) return;
      state.handoffForm = normalizeHandoffForm(item);
      state.handoffRecordId = state.handoffForm.record_id || "";
      renderHandoffComposer();
      handoffStatusEl.textContent = `Loaded saved handoff ${recordId}.`;
    }

    function findSavedHandoff(recordId) {
      const saved = (((state.detail || {}).run || {}).handoff || {}).saved || [];
      return saved.find((item) => item.record_id === recordId) || null;
    }

    function resetHandoffToDraft() {
      const handoff = (state.detail && state.detail.run && state.detail.run.handoff) || { draft: { snippets: [] } };
      state.handoffForm = normalizeHandoffForm(handoff.draft || {});
      state.handoffRecordId = "";
      renderHandoffComposer();
      handoffStatusEl.textContent = "Loaded a fresh draft from the current run.";
    }

    function renderProposalSeedComposer() {
      const proposalSeed = (state.detail && state.detail.run && state.detail.run.proposal_seed) || { draft: { snippets: [] }, saved: [] };
      if (!state.proposalSeedForm) {
        state.proposalSeedForm = normalizeProposalSeedForm((proposalSeed.saved && proposalSeed.saved[0]) || proposalSeed.draft || {});
        state.proposalSeedRecordId = state.proposalSeedForm.record_id || "";
      }
      const form = state.proposalSeedForm;
      document.getElementById("proposalSeedTitle").value = form.title || "";
      document.getElementById("proposalSeedCommand").value = form.copy_command || "";
      document.getElementById("proposalSeedDirection").value = form.research_direction || "";
      document.getElementById("proposalSeedTemplate").value = form.proposal_template_text || "{}";
      document.getElementById("proposalSeedNotes").value = form.planning_notes || "";

      const snippetListEl = document.getElementById("proposalSeedSnippetList");
      snippetListEl.innerHTML = (form.snippets || []).length
        ? form.snippets.map((snippet, index) => `
            <div class="snippet-item">
              <div class="snippet-head">
                <label>
                  <input type="checkbox" data-proposal-snippet-checkbox="${index}" ${snippet.selected ? "checked" : ""}>
                  <span>${escapeHtml(snippet.title || `Snippet ${index + 1}`)}</span>
                </label>
              </div>
              <textarea data-proposal-snippet-body="${index}">${escapeHtml(snippet.body || "")}</textarea>
            </div>
          `).join("")
        : '<div class="muted">No snippets available for this run.</div>';

      document.querySelectorAll("[data-proposal-snippet-checkbox]").forEach((el) => {
        el.addEventListener("input", updateProposalSeedPreview);
      });
      document.querySelectorAll("[data-proposal-snippet-body]").forEach((el) => {
        el.addEventListener("input", updateProposalSeedPreview);
      });
      [
        "proposalSeedTitle",
        "proposalSeedDirection",
        "proposalSeedTemplate",
        "proposalSeedNotes",
      ].forEach((id) => {
        document.getElementById(id).oninput = updateProposalSeedPreview;
      });

      const savedListEl = document.getElementById("savedProposalSeedList");
      savedListEl.innerHTML = (proposalSeed.saved || []).length
        ? proposalSeed.saved.map((item) => `
            <div class="record">
              <div><strong>${escapeHtml(item.title || item.record_id)}</strong></div>
              <div class="muted">${escapeHtml(item.research_direction || "")}</div>
              <div class="muted">${escapeHtml(item.updated_at || "")}</div>
              <div class="saved-handoff-actions">
                <button class="secondary" data-load-proposal-seed="${escapeAttr(item.record_id)}">Load</button>
                <button class="secondary" data-copy-saved-proposal-command="${escapeAttr(item.record_id)}">Copy CLI Command</button>
              </div>
            </div>
          `).join("")
        : '<div class="muted">No saved proposal seeds yet.</div>';
      document.querySelectorAll("[data-load-proposal-seed]").forEach((el) => {
        el.addEventListener("click", () => loadSavedProposalSeed(el.dataset.loadProposalSeed));
      });
      document.querySelectorAll("[data-copy-saved-proposal-command]").forEach((el) => {
        el.addEventListener("click", async () => {
          const item = findSavedProposalSeed(el.dataset.copySavedProposalCommand);
          if (!item || !item.copy_command) {
            proposalSeedStatusEl.textContent = "No saved CLI command is available for that proposal seed.";
            return;
          }
          await copyTextToClipboard(item.copy_command);
          proposalSeedStatusEl.textContent = "Saved proposal seed CLI command copied.";
        });
      });

      updateProposalSeedPreview();
    }

    function normalizeProposalSeedForm(value) {
      const proposalTemplate = value.proposal_template && typeof value.proposal_template === "object" ? value.proposal_template : {};
      return {
        record_id: value.record_id || "",
        title: value.title || "",
        research_direction: value.research_direction || "",
        proposal_template: proposalTemplate,
        proposal_template_text: JSON.stringify(proposalTemplate, null, 2),
        planning_notes: value.planning_notes || "",
        snippets: Array.isArray(value.snippets) ? value.snippets.map((snippet) => ({
          title: snippet.title || "",
          body: snippet.body || "",
          selected: snippet.selected !== false,
        })) : [],
        copy_command: value.copy_command || "",
      };
    }

    function readProposalSeedForm() {
      const snippets = (state.proposalSeedForm && state.proposalSeedForm.snippets || []).map((snippet, index) => ({
        title: snippet.title || "",
        body: document.querySelector(`[data-proposal-snippet-body="${index}"]`)?.value || "",
        selected: Boolean(document.querySelector(`[data-proposal-snippet-checkbox="${index}"]`)?.checked),
      }));
      const templateText = document.getElementById("proposalSeedTemplate").value.trim() || "{}";
      return {
        record_id: state.proposalSeedRecordId || "",
        title: document.getElementById("proposalSeedTitle").value.trim(),
        research_direction: document.getElementById("proposalSeedDirection").value.trim(),
        proposal_template_text: templateText,
        planning_notes: document.getElementById("proposalSeedNotes").value.trim(),
        snippets,
      };
    }

    function parseProposalTemplateOrNull(text) {
      try {
        const parsed = JSON.parse(text);
        if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return null;
        return parsed;
      } catch (_error) {
        return null;
      }
    }

    function buildProposalSeedPreview(form) {
      const parts = [];
      if (form.title) parts.push(`Title: ${form.title}`);
      if (form.research_direction) parts.push(`Research direction: ${form.research_direction}`);
      const template = parseProposalTemplateOrNull(form.proposal_template_text || "{}");
      parts.push(`Proposal template:\n${template ? JSON.stringify(template, null, 2) : "[invalid JSON]"}`);
      if (form.planning_notes) parts.push(`Planning notes: ${form.planning_notes}`);
      const selected = (form.snippets || []).filter((snippet) => snippet.selected && snippet.body);
      if (selected.length) {
        parts.push("Source context:");
        for (const snippet of selected) {
          parts.push(`[${snippet.title}]\n${snippet.body}`);
        }
      }
      return parts.join("\n\n").trim();
    }

    function updateProposalSeedPreview() {
      const form = readProposalSeedForm();
      state.proposalSeedForm = {
        ...form,
        copy_command: state.proposalSeedForm && state.proposalSeedForm.copy_command ? state.proposalSeedForm.copy_command : "",
      };
      document.getElementById("proposalSeedPreview").textContent = buildProposalSeedPreview(form);
      document.getElementById("proposalSeedCommand").value = state.proposalSeedForm.copy_command || "";
    }

    async function saveProposalSeed() {
      const selected = state.selected;
      if (!selected) return;
      const raw = readProposalSeedForm();
      const proposalTemplate = parseProposalTemplateOrNull(raw.proposal_template_text);
      if (!proposalTemplate) {
        proposalSeedStatusEl.textContent = "Proposal template must be valid JSON object syntax.";
        return;
      }
      proposalSeedStatusEl.textContent = "Saving proposal seed...";
      const response = await fetch(`/api/runs/${encodeURIComponent(state.selected.profile_name)}/${encodeURIComponent(state.selected.record_id)}/proposal-seeds`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          record_id: raw.record_id,
          title: raw.title,
          research_direction: raw.research_direction,
          proposal_template: proposalTemplate,
          planning_notes: raw.planning_notes,
          snippets: raw.snippets,
        }),
      });
      const data = await response.json();
      if (selected !== state.selected) return;
      if (!response.ok) {
        proposalSeedStatusEl.textContent = data.detail || "Failed to save proposal seed.";
        return;
      }
      state.detail.run.proposal_seed.saved = data.saved_proposal_seeds || [];
      state.proposalSeedForm = normalizeProposalSeedForm(data.proposal_seed || {});
      state.proposalSeedRecordId = state.proposalSeedForm.record_id || "";
      proposalSeedStatusEl.textContent = `Saved proposal seed ${state.proposalSeedRecordId}.`;
      renderProposalSeedComposer();
    }

    async function copyProposalSeedCommand() {
      const command = document.getElementById("proposalSeedCommand").value || "";
      if (!command.trim()) {
        proposalSeedStatusEl.textContent = "Save the proposal seed first to get a stable CLI command.";
        return;
      }
      await copyTextToClipboard(command);
      proposalSeedStatusEl.textContent = "Proposal seed CLI command copied.";
    }

    function loadSavedProposalSeed(recordId) {
      const item = findSavedProposalSeed(recordId);
      if (!item) return;
      state.proposalSeedForm = normalizeProposalSeedForm(item);
      state.proposalSeedRecordId = state.proposalSeedForm.record_id || "";
      renderProposalSeedComposer();
      proposalSeedStatusEl.textContent = `Loaded saved proposal seed ${recordId}.`;
    }

    function findSavedProposalSeed(recordId) {
      const saved = (((state.detail || {}).run || {}).proposal_seed || {}).saved || [];
      return saved.find((item) => item.record_id === recordId) || null;
    }

    function resetProposalSeedToDraft() {
      const proposalSeed = (state.detail && state.detail.run && state.detail.run.proposal_seed) || { draft: { snippets: [] } };
      state.proposalSeedForm = normalizeProposalSeedForm(proposalSeed.draft || {});
      state.proposalSeedRecordId = "";
      renderProposalSeedComposer();
      proposalSeedStatusEl.textContent = "Loaded a fresh proposal seed draft from the current run.";
    }

    async function copyTextToClipboard(text) {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(text);
        return;
      }
      const helper = document.createElement("textarea");
      helper.value = text;
      document.body.appendChild(helper);
      helper.select();
      document.execCommand("copy");
      document.body.removeChild(helper);
    }

    function renderGraphInto(svgId, nodesId, edgesId, graph) {
      const nodes = graph.nodes || [];
      const edges = graph.edges || [];
      document.getElementById(nodesId).innerHTML = nodes.length
        ? nodes.map((node) => `<div class="record"><strong>${escapeHtml(node.entity_type || node.node_type || "")}</strong> · ${escapeHtml(node.key || node.node_key || "")}</div>`).join("")
        : '<div class="muted">No nodes.</div>';
      document.getElementById(edgesId).innerHTML = edges.length
        ? edges.map((edge) => `<div class="record">${escapeHtml(edge.relation_type || edge.edge_type || "")}: ${escapeHtml(edge.source_key || "")} → ${escapeHtml(edge.target_key || "")}</div>`).join("")
        : '<div class="muted">No edges.</div>';

      const svg = document.getElementById(svgId);
      svg.innerHTML = "";
      if (!nodes.length) return;

      const width = 900;
      const height = 420;
      const cx = width / 2;
      const cy = height / 2;
      const radius = Math.min(width, height) * 0.32;
      const positioned = nodes.map((node, index) => {
        const angle = (Math.PI * 2 * index) / Math.max(nodes.length, 1);
        return {
          ...node,
          x: cx + Math.cos(angle) * radius,
          y: cy + Math.sin(angle) * radius,
        };
      });
      const byKey = new Map(positioned.map((node) => [node.key || node.node_key, node]));

      for (const edge of edges) {
        const source = byKey.get(edge.source_key);
        const target = byKey.get(edge.target_key);
        if (!source || !target) continue;
        const line = document.createElementNS("http://www.w3.org/2000/svg", "line");
        line.setAttribute("x1", source.x);
        line.setAttribute("y1", source.y);
        line.setAttribute("x2", target.x);
        line.setAttribute("y2", target.y);
        line.setAttribute("stroke", "#c8b9a5");
        line.setAttribute("stroke-width", "2");
        svg.appendChild(line);
      }

      for (const node of positioned) {
        const circle = document.createElementNS("http://www.w3.org/2000/svg", "circle");
        circle.setAttribute("cx", node.x);
        circle.setAttribute("cy", node.y);
        circle.setAttribute("r", 28);
        circle.setAttribute("fill", "#0b6e4f");
        svg.appendChild(circle);

        const label = document.createElementNS("http://www.w3.org/2000/svg", "text");
        label.setAttribute("x", node.x);
        label.setAttribute("y", node.y + 5);
        label.setAttribute("text-anchor", "middle");
        label.setAttribute("fill", "white");
        label.setAttribute("font-size", "11");
        label.textContent = (node.name || node.key || "").slice(0, 12);
        svg.appendChild(label);
      }
    }

    function linkUrl(url){return /^https?:\/\//i.test(url)?escapeAttr(url):"#"}
    function metaItem(label, value) {
      return `<div class="meta-item"><div class="muted">${escapeHtml(label)}</div><div>${["MLflow Run","MLflow UI"].includes(label) && String(value).startsWith("<a href=")?value:escapeHtml(value)}</div></div>`;
    }

    function chip(text) {
      return `<span class="chip">${escapeHtml(String(text || ""))}</span>`;
    }

    function metricText(run) {
      if (!run.primary_metric_name) return "metric=n/a";
      return `${run.primary_metric_name}=${run.primary_metric_value ?? "n/a"}`;
    }

    function parseNumericFilter(value) {
      const text = String(value || "").trim();
      if (!text) return null;
      const parsed = Number(text);
      return Number.isFinite(parsed) ? parsed : null;
    }

    function isFinishedRun(run) {
      return (run.source || "") !== "pipeline_memory";
    }

    function runStatusMatches(run, showFinished, showUnfinished) {
      if (!showFinished && !showUnfinished) return false;
      return isFinishedRun(run) ? showFinished : showUnfinished;
    }

    function hasOrphans(totals) {
      return [
        totals.orphan_chroma_records,
        totals.orphan_neo4j_records,
        totals.orphan_artifact_metadata_records,
        totals.orphan_artifact_storage_objects,
      ].some((value) => Number(value || 0) > 0);
    }

    function escapeHtml(value) {
      return String(value ?? "")
        .replaceAll("&", "&amp;")
        .replaceAll("<", "&lt;")
        .replaceAll(">", "&gt;")
        .replaceAll('"', "&quot;")
        .replaceAll("'", "&#39;");
    }

    function escapeAttr(value) {
      return escapeHtml(value);
    }

    document.querySelectorAll(".tab").forEach((tab) => {
      tab.addEventListener("click", () => {
        document.querySelectorAll(".tab").forEach((el) => el.classList.remove("active"));
        document.querySelectorAll(".tab-pane").forEach((el) => el.classList.remove("active"));
        tab.classList.add("active");
        document.getElementById(`tab-${tab.dataset.tab}`).classList.add("active");
      });
    });

    handle("loadDiagnostics", loadDiagnostics, diagnosticsJsonEl);
    handle("scanOrphans", scanOrphans, orphanSummaryEl);
    deleteOrphansEl.addEventListener("click", async () => {
      const scan = document.getElementById("scanOrphans");
      scan.disabled = true;
      try { await deleteOrphans(); }
      catch { orphanSummaryEl.textContent = "Deletion could not be confirmed. Scan again to check storage."; }
      finally { scan.disabled = false; }
    });
    handle("saveHandoff", saveHandoff, handoffStatusEl);
    document.getElementById("copyHandoffPrompt").addEventListener("click", copyHandoffPrompt);
    document.getElementById("copyHandoffCommand").addEventListener("click", copyHandoffCommand);
    document.getElementById("newHandoffDraft").addEventListener("click", resetHandoffToDraft);
    handle("saveProposalSeed", saveProposalSeed, proposalSeedStatusEl);
    document.getElementById("copyProposalSeedCommand").addEventListener("click", copyProposalSeedCommand);
    document.getElementById("newProposalSeedDraft").addEventListener("click", resetProposalSeedToDraft);
    document.getElementById("textPanels").addEventListener("click", async (event) => {
      const button = event.target.closest("[data-copy-next-step-command]");
      if (!button || !state.detail || !state.detail.run) return;
      const recordId = button.dataset.copyNextStepCommand || "";
      const item = (state.detail.run.next_steps || []).find((step) => (step.record_id || "") === recordId);
      if (!item || !item.copy_command) return;
      await copyTextToClipboard(item.copy_command);
    });

window.Inspector={open:selectRun};
})();
