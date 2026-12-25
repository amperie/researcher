/** Shared diagnostics controller against real disposable provider/host routes. */
import { test, expect, type Page } from "@playwright/test";
import fs from "node:fs/promises";

async function mount(page: Page) {
  // Isolated top-level fixture document; all API requests are still real.
  // The browser imports exactly the same built modules/CSS as /ui.
  await page.route("**/__diagnostics_test__", route => route.fulfill({
    contentType: "text/html",
    body: '<!doctype html><html lang="en"><head><title>Diagnostics test</title><link rel="stylesheet" href="/static/ui/styles.css"></head><body></body></html>',
  }));
  await page.goto("/__diagnostics_test__");
  await page.evaluate(async () => {
    const modulePath = "/static/ui/diagnostics/tools.js";
    const apiPath = "/static/ui/api/client.js";
    const { createTools } = await import(modulePath);
    const { api } = await import(apiPath);
    const rows = await api.resources("workspace");
    const scope = rows.runs.find((row: { title: string }) => row.title === "Historical weigh station observations");
    if (!scope) throw Error("Legacy provider fixture not found");
    const request = { scope, view: "overview" };
    const response = await api.resource(request);
    request.scope = response.scope;
    const context = { request, response };
    const file = response.presentation.models.flatMap((m: { type: string; items?: unknown[] }) =>
      m.type === "artifact_list" ? m.items : []).find((item: { label: string }) => item.label === "Predictions");
    if (!file) throw Error("Fixture predictions ref not found");
    // Isolated controller mount, not a competing global shell modal.
    document.body.replaceChildren();
    const dialog = document.createElement("dialog");
    dialog.className = "ui-dialog";
    dialog.id = "test-tool-dialog";
    const tools = createTools(dialog, api, { openLink: () => {} });
    const add = (label: string, click: () => unknown) => {
      const trigger = document.createElement("button");
      trigger.textContent = label;
      trigger.onclick = () => { void click(); };
      document.body.append(trigger);
    };
    add("Open predictions", () => tools.openArtifact(file.ref, file.label, file.kind, context));
    add("Open state", () => tools.openOriginal(context, "state"));
    add("Open changes", () => tools.openOriginal(context, "changes"));
    add("Open original", () => tools.openOriginal(context, "original"));
    add("Unknown ref", () => tools.openArtifact("forged-ref", "Forged", "json", context));
    add("Wrong scope", () => tools.openArtifact(file.ref, file.label, file.kind,
      { request: { ...request, scope: { ...request.scope, namespace: "provider999" } }, response }));
    add("Changed stage", () => tools.openOriginal({ request, response: { ...response,
      selection: { ...response.selection, loops: response.selection.loops.map((loop: { title: string; steps: unknown[] }) =>
        ({ ...loop, steps: loop.steps.map((step: object) => ({ ...step, title: "Old changed stage identity" })) })) } } }, "state"));
    document.body.append(dialog);
    (window as unknown as { diagnosticsTest: unknown }).diagnosticsTest = { file, context, dialog, tools, api, createTools };
  });
}

test("prediction preview filter, exact JSON download, focus restored on close", async ({ page }) => {
  await mount(page);
  const trigger = page.getByRole("button", { name: "Open predictions" });
  await trigger.click();
  const dialog = page.getByRole("dialog", { name: "Predictions" });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByText("What is 3 + 3?", { exact: true })).toBeVisible();
  await expect(dialog.locator(".ui-prediction-card")).toHaveCount(3);
  await dialog.getByRole("checkbox", { name: "Incorrect only" }).check();
  await expect(dialog.locator(".ui-prediction-card")).toHaveCount(1);
  await expect(dialog.getByText("What is 3 + 3?", { exact: true })).toBeVisible();
  const downloading = page.waitForEvent("download");
  await dialog.getByRole("button", { name: "Download JSON" }).click();
  const downloaded = await downloading;
  const path = await downloaded.path();
  expect(path).toBeTruthy();
  const data = JSON.parse(await fs.readFile(path!, "utf8"));
  expect(data).toHaveLength(3);
  expect(data[1].correct).toBe(false);
  await page.keyboard.press("Escape");
  await expect(dialog).not.toBeVisible();
  await expect(trigger).toBeFocused();
});

test("original, state and changed snapshots retain captured fields", async ({ page }) => {
  await mount(page);
  await page.getByRole("button", { name: "Open state" }).click();
  let dialog = page.getByRole("dialog", { name: "Saved state" });
  await expect(dialog.getByText(/current original evidence/i)).toBeVisible();
  await dialog.getByRole("button",{name:"Raw JSON",exact:true}).click();
  await expect(dialog.locator("pre")).toContainText('"weight": 9');
  await dialog.getByRole("button", { name: "Close" }).click();
  await page.getByRole("button", { name: "Open changes" }).click();
  dialog = page.getByRole("dialog", { name: "Recorded changes" });
  await expect(dialog.getByText(/Compared with Reference measurement/)).toBeVisible();
  await dialog.getByText("Changed · weight", { exact: true }).click();
  await expect(dialog.getByRole("heading", { name: "Before" })).toBeVisible();
  await expect(dialog.locator(".ui-evidence-prose:visible").first()).toHaveText("8");
  await expect(dialog.locator(".ui-evidence-prose:visible").last()).toHaveText("9");
  await dialog.getByRole("button", { name: "Close" }).click();
  await page.getByRole("button", { name: "Open original" }).click();
  dialog = page.getByRole("dialog", { name: "Original evidence" });
  await dialog.getByRole("button",{name:"Raw JSON",exact:true}).click();
  await expect(dialog.locator("pre")).toContainText("Reference measurement");
  await dialog.getByRole("button", { name: "Close" }).click();
  await page.getByRole("button", { name: "Changed stage" }).click();
  await expect(page.getByRole("dialog").getByText(/selected stage could not be matched/)).toBeVisible();
  await expect(page.getByRole("dialog").locator("pre")).toHaveCount(0);
});

test("forged scope/ref fail locally and stale revision shows recovery", async ({ page }) => {
  await mount(page);
  let artifactRequests = 0;
  await page.route("**/api/presentation/v1/artifact?**", async route => {
    artifactRequests += 1;
    await route.fulfill({ status: 409, json: { detail: "Presentation changed" } });
  });
  for (const name of ["Unknown ref", "Wrong scope"]) {
    await page.getByRole("button", { name }).click();
    await expect(page.getByRole("dialog").getByText(/not declared by the selected presentation/)).toBeVisible();
    await page.getByRole("dialog").getByRole("button", { name: "Close" }).click();
  }
  expect(artifactRequests).toBe(0);
  await page.getByRole("button", { name: "Open predictions" }).click();
  await expect(page.getByRole("dialog").getByText(/presentation changed.*refresh/i)).toBeVisible();
  await expect(page.getByRole("dialog").getByRole("button", { name: "Retry" })).toHaveCount(0);
  expect(artifactRequests).toBe(1);
});

test("late artifact result after close cannot overwrite reopened modal", async ({ page }) => {
  await mount(page);
  await page.evaluate(() => {
    const setup = (window as any).diagnosticsTest;
    let resolve!: (value: unknown) => void;
    const slow = new Promise(r => { resolve = r; });
    const dialog = setup.dialog;
    const controller = setup.createTools(dialog, {
      ...setup.api,
      artifact: () => slow,
    }, { openLink: () => {} });
    void controller.openArtifact(setup.file.ref, setup.file.label, setup.file.kind, setup.context);
    controller.close();
    void controller.openOriginal(setup.context);
    resolve([{ id: "STALE-RESULT", question: "must not render", correct: false }]);
  });
  const dialog = page.getByRole("dialog", { name: "Original evidence" });
  await dialog.getByRole("button",{name:"Raw JSON",exact:true}).click();
  await expect(dialog.locator("pre")).toContainText("Reference measurement");
  await expect(dialog.getByText("must not render")).toHaveCount(0);
});

test("visible metric can open declared evidence even without a list section; hidden-only ref cannot", async ({ page }) => {
  await mount(page);
  await page.evaluate(() => {
    const setup = (window as any).diagnosticsTest;
    const presentation = setup.context.response.presentation;
    const ids = presentation.models.filter((m: { type: string }) => m.type === "artifact_list").map((m: { id: string }) => m.id);
    const context = { ...setup.context, response: { ...setup.context.response,
      presentation: { ...presentation,
        sections: presentation.sections.filter((s: { model_ref: string }) => !ids.includes(s.model_ref)) } } };
    (window as any).diagnosticsTest.contextWithoutList = context;
    void setup.tools.openArtifact(setup.file.ref, setup.file.label, setup.file.kind, context);
  });
  await expect(page.getByRole("dialog").getByText("What is 3 + 3?", { exact: true })).toBeVisible();
  await page.getByRole("dialog").getByRole("button", { name: "Close" }).click();
  await page.evaluate(() => {
    const setup = (window as any).diagnosticsTest;
    const context = setup.contextWithoutList;
    context.response.presentation.sections = [];
    context.response.presentation.actions = [];
    void setup.tools.openArtifact(setup.file.ref, setup.file.label, setup.file.kind, context);
  });
  await expect(page.getByRole("dialog").getByText(/not declared by the selected presentation/)).toBeVisible();
});

test("readable diagnostic values preserve the complete original when switching or copying", async ({page}) => {
  await mount(page);
  await page.getByRole("button", {name:"Open state"}).click();
  const panel = page.getByRole("dialog").locator(".ui-reader").filter({hasText:"weight"}).first();
  await expect(panel.getByRole("button",{name:"Readable"})).toHaveAttribute("aria-pressed","true");
  await expect(panel.getByText("weight",{exact:true})).toBeVisible();
  await panel.getByRole("button",{name:"Raw JSON"}).click();
  const original = await panel.locator("pre").textContent();
  const copied = page.evaluate(() => new Promise<string>(resolve => {
    document.addEventListener("copy", () => resolve((document.activeElement as HTMLTextAreaElement).value), {once:true});
  }));
  await panel.getByRole("button",{name:"Copy original"}).click();
  expect(await copied).toBe(original);
  await panel.getByRole("button",{name:"Readable"}).click();
  await expect(panel.getByText("weight",{exact:true})).toBeVisible();
});
