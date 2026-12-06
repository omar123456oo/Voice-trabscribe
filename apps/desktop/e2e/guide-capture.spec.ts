import {
  expect,
  test,
  type ElectronApplication,
  type Page,
} from "@playwright/test";
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import {
  APP_DIR,
  createProjectViaUi,
  fillDialogField,
  invoke,
  launch,
  stubOpenDialog,
  waitEngineReady,
} from "./app";

/**
 * Generates the screenshots of the in-app User Guide from a REAL run (real engine, real models, real
 * speech). Not part of the normal e2e suite: it needs installed models and a speech file, so it only
 * runs with OVI_CAPTURE_GUIDE=1, OVI_GUIDE_DATA (data dir with models) and OVI_GUIDE_AUDIO (speech file).
 *
 *   OVI_CAPTURE_GUIDE=1 OVI_GUIDE_DATA=/path/data OVI_GUIDE_AUDIO=/path/demo.wav npx playwright test e2e/guide-capture.spec.ts
 */
const ENABLED = process.env.OVI_CAPTURE_GUIDE === "1";
const OUT = join(APP_DIR, "src", "renderer", "assets", "guide");

interface Job {
  jobType: string;
  status: string;
  errorMessage?: string | null;
}

async function setLang(page: Page, lang: "en" | "ar"): Promise<void> {
  if ((await page.locator("html").getAttribute("lang")) !== lang)
    await page.getByTestId("lang-toggle").click();
  await expect(page.locator("html")).toHaveAttribute("lang", lang);
  await page.waitForTimeout(250);
}

async function focusOn(page: Page, testId?: string): Promise<void> {
  if (testId) {
    // Bring the target to the top, then back off a little so its heading and the controls above stay visible.
    await page.getByTestId(testId).evaluate((el) => {
      el.scrollIntoView({ block: "start" });
      let p: HTMLElement | null = el.parentElement;
      while (
        p &&
        !(
          /(auto|scroll)/.test(getComputedStyle(p).overflowY) &&
          p.scrollHeight > p.clientHeight
        )
      ) {
        p = p.parentElement;
      }
      (p ?? document.scrollingElement)?.scrollBy(0, -170);
    });
  }
  await page.waitForTimeout(400);
}

/**
 * Screenshot the window in English and Arabic. `reopen` re-opens a dialog after the language switch;
 * `focus` is the test id scrolled to the top of the view before each screenshot.
 */
async function shot(
  page: Page,
  name: string,
  reopen?: () => Promise<void>,
  focus?: string,
): Promise<void> {
  await focusOn(page, focus);
  await page.screenshot({ path: join(OUT, `${name}-en.png`) });
  if (reopen) await page.keyboard.press("Escape");
  await setLang(page, "ar");
  if (reopen) await reopen();
  await focusOn(page, focus);
  await page.screenshot({ path: join(OUT, `${name}-ar.png`) });
  if (reopen) await page.keyboard.press("Escape");
  await setLang(page, "en");
  if (reopen) await reopen();
}

async function waitJob(
  page: Page,
  type: string,
  timeoutMs: number,
): Promise<void> {
  const start = Date.now();
  for (;;) {
    const jobs = await invoke<Job[]>(page, "jobs:list", {});
    const mine = jobs.filter((j) => j.jobType === type);
    const latest = mine[0];
    if (
      latest &&
      latest.status === "completed" &&
      !mine.some((j) => j.status === "queued" || j.status === "running")
    )
      return;
    if (latest && latest.status === "failed")
      throw new Error(`${type} failed: ${latest.errorMessage ?? "unknown"}`);
    if (Date.now() - start > timeoutMs) throw new Error(`${type} timed out`);
    await page.waitForTimeout(1500);
  }
}

async function sizeWindow(app: ElectronApplication): Promise<void> {
  await app.evaluate(({ BrowserWindow }) => {
    const w = BrowserWindow.getAllWindows()[0];
    w.setSize(1360, 880);
    w.center();
  });
}

test.skip(!ENABLED, "guide capture runs only with OVI_CAPTURE_GUIDE=1");
test.setTimeout(30 * 60_000);

test("capture user guide screenshots", async () => {
  mkdirSync(OUT, { recursive: true });
  const audio = process.env.OVI_GUIDE_AUDIO!;
  const { app, page } = await launch(process.env.OVI_GUIDE_DATA!);
  try {
    await sizeWindow(app);
    await waitEngineReady(page);
    await setLang(page, "en");
    await shot(page, "01-dashboard");

    await page.getByTestId("nav-transcription").click();
    await expect(page.getByTestId("model-table")).toBeVisible();
    await shot(page, "02-models");

    await page.getByTestId("nav-projects").click();
    const openCreate = async () => {
      await page.getByTestId("create-project").click();
      await fillDialogField(
        page,
        "project-name",
        "Demo meeting – اجتماع تجريبي",
      );
    };
    await openCreate();
    await shot(page, "03-create-project", openCreate);
    await page.getByTestId("create-submit").click();
    await page
      .getByRole("link", { name: "Demo meeting – اجتماع تجريبي", exact: true })
      .click();
    await expect(page.getByTestId("project-title")).toBeVisible();
    await shot(page, "04-project-empty");

    await page.getByTestId("import").click();
    await stubOpenDialog(app, [audio]);
    await page.getByTestId("pick-files").click();
    await expect(
      page.locator('[data-testid="candidates"] tbody tr'),
    ).toHaveCount(1);
    await shot(page, "05-import");
    await page.getByTestId("import-selected").click();
    await waitJob(page, "import_audio", 60_000);
    await page.getByRole("link", { name: "Open project" }).click();
    await page
      .locator('[data-testid="recordings-table"] tbody tr')
      .first()
      .click();
    await expect(page.getByTestId("transcribe")).toBeEnabled();
    await shot(page, "06-recording");

    const openTranscribe = async () => {
      await page.getByTestId("transcribe").click();
      await expect(page.getByTestId("transcribe-submit")).toBeVisible();
    };
    await openTranscribe();
    await shot(page, "07-transcribe-dialog", openTranscribe);
    await page.getByTestId("transcribe-submit").click();
    await waitJob(page, "transcribe", 10 * 60_000);
    await page.getByTestId("tab-recordings").click();
    await page
      .locator('[data-testid="recordings-table"] tbody tr')
      .first()
      .click();
    await expect(
      page.locator('[data-testid="transcript-segments"] li').first(),
    ).toBeVisible({ timeout: 30_000 });
    await shot(page, "08-transcript", undefined, "transcript");

    const openEnhance = async () => {
      await page.getByTestId("enhance").click();
      await expect(page.getByTestId("enhance-submit")).toBeVisible();
    };
    await page.getByTestId("player").scrollIntoViewIfNeeded();
    await openEnhance();
    await shot(page, "09-enhance-dialog", openEnhance);
    await page.getByTestId("enhance-submit").click();
    await waitJob(page, "enhance", 10 * 60_000);
    await page.getByTestId("tab-recordings").click();
    await page
      .locator('[data-testid="recordings-table"] tbody tr')
      .first()
      .click();
    await expect(page.getByTestId("ab-enhanced")).toBeEnabled({
      timeout: 30_000,
    });
    await page.getByTestId("ab-enhanced").click();
    await shot(page, "10-ab-compare", undefined, "player");

    await page.getByTestId("diarize").click();
    await waitJob(page, "diarize", 10 * 60_000);
    await page.getByTestId("tab-recordings").click();
    await page
      .locator('[data-testid="recordings-table"] tbody tr')
      .first()
      .click();
    await expect(page.getByTestId("speakers-table")).toBeVisible({
      timeout: 30_000,
    });
    await page.getByTestId("suggest-roles").click();
    await expect(page.getByTestId("speaker-role").first()).toBeVisible();
    await shot(page, "11-speakers", undefined, "speakers-panel");

    await page.getByTestId("analyze-topics").click();
    await waitJob(page, "analyze_topics", 20 * 60_000);
    await page.getByTestId("tab-recordings").click();
    await page
      .locator('[data-testid="recordings-table"] tbody tr')
      .first()
      .click();
    await expect(page.getByTestId("topics-list")).toBeVisible({
      timeout: 30_000,
    });
    await shot(page, "12-topics", undefined, "topics-panel");

    await page.getByTestId("nav-reports").click();
    await expect(page.getByTestId("reports-table")).toBeVisible();
    await page.getByTestId("report-type").selectOption("C");
    await shot(page, "13-reports");

    await page.getByTestId("nav-speakers").click();
    await expect(page.getByTestId("speakers-table")).toBeVisible();
    await shot(page, "14-speakers-screen");

    await page.getByTestId("nav-topics").click();
    await expect(page.getByTestId("topics-list")).toBeVisible();
    await shot(page, "15-topics-screen");

    await page.getByTestId("nav-jobs").click();
    await shot(page, "16-jobs");

    await page.getByTestId("nav-recording/new").click();
    await shot(page, "17-live-recording");

    await page.getByTestId("nav-settings").click();
    await shot(page, "18-settings");
  } finally {
    await app.close();
  }
});
