import { test, expect } from "@playwright/test";
import path from "node:path";

test("saved sections and cross-page paragraphs navigate without invoking a model", async ({
  page,
  request,
}) => {
  const failures: string[] = [];
  page.on("pageerror", (error) => failures.push(error.message));
  const posts: string[] = [];
  page.on("request", (request) => {
    if (request.method() === "POST") posts.push(request.url());
  });
  await page.goto("/");
  await page
    .getByRole("treeitem", { name: "2. Fees and Payment", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "2. Fees and Payment" }).first(),
  ).toBeVisible();
  await page.locator('[data-block-id="blk_s2_notice_p1"]').click();
  await expect(page.getByText("Fragment 1 of 2")).toBeVisible();
  await expect(page.locator(".source-highlight")).toHaveCount(1);
  await expect(
    page.getByRole("spinbutton", { name: "PDF page number" }),
  ).toHaveValue("1");
  await page.getByRole("button", { name: "Next source fragment" }).click();
  await expect(
    page.getByRole("spinbutton", { name: "PDF page number" }),
  ).toHaveValue("2");
  await expect(page.locator(".source-highlight")).toHaveCount(1);
  const before = await page.locator(".source-highlight").boundingBox();
  await page.getByRole("button", { name: "Zoom in", exact: true }).click();
  await expect
    .poll(
      async () =>
        (await page.locator(".source-highlight").boundingBox())?.width,
    )
    .toBeGreaterThan(before!.width);
  await page.getByRole("button", { name: "Rotate PDF clockwise" }).click();
  await expect
    .poll(async () => {
      const box = await page.locator(".source-highlight").boundingBox();
      return box ? box.height > box.width : false;
    })
    .toBe(true);
  expect(posts).toEqual([]);
  expect(failures).toEqual([]);
});

test("PDF preview survives browser interception of PDF responses", async ({
  page,
}) => {
  await page.route("**/api/documents/*/pdf*", async (route) => {
    const response = await route.fetch();
    if (
      ["application/pdf", "application/octet-stream"].some((type) =>
        response.headers()["content-type"]?.startsWith(type),
      )
    ) {
      await route.fulfill({ status: 204, body: "" });
      return;
    }
    await route.fulfill({ response });
  });
  await page.goto("/");
  await expect(page.locator(".react-pdf__Page__canvas")).toBeVisible();
  await page
    .getByRole("treeitem", { name: "2.2 Service Credits", exact: true })
    .click();
  await expect(
    page.getByRole("spinbutton", { name: "PDF page number" }),
  ).toHaveValue("2");
  await expect(
    page.locator('.react-pdf__Page[data-page-number="2"] canvas'),
  ).toBeVisible();
  await expect(page.locator(".source-highlight")).toHaveCount(1);
});

test("an empty PDF response can be retried in the source pane", async ({
  page,
}) => {
  let emptyResponse = true;
  await page.route("**/api/documents/*/pdf*", async (route) => {
    if (emptyResponse) {
      await route.fulfill({ status: 204, body: "" });
      return;
    }
    await route.continue();
  });
  await page.goto("/");
  await expect(
    page.getByText("The original PDF response was empty or invalid."),
  ).toBeVisible();
  emptyResponse = false;
  await page.getByRole("button", { name: "Retry PDF preview" }).click();
  await expect(page.locator(".react-pdf__Page__canvas")).toBeVisible();
});

test("table, image, search, resizing, and export remain usable", async ({
  page,
}) => {
  await page.goto("/");
  await page
    .getByRole("treeitem", { name: "2.1 Payment Timing", exact: true })
    .click();
  await expect(page.getByRole("table")).toBeVisible();
  await expect(page.getByRole("cell", { name: "99.90%" })).toBeVisible();
  await page
    .getByRole("treeitem", { name: "2.2 Service Credits", exact: true })
    .click();
  await expect(
    page.getByRole("img", { name: "Annex A reference architecture" }),
  ).toBeVisible();
  await page.getByRole("textbox", { name: "Search headings" }).fill("Payment");
  await expect(page.getByRole("treeitem")).toHaveCount(2);
  await page.getByRole("textbox", { name: "Search headings" }).clear();
  const separator = page.getByRole("separator", {
    name: "Resize outline panel",
  });
  await separator.focus();
  await page.keyboard.press("ArrowRight");
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export bundle" }).click();
  expect((await download).suggestedFilename()).toBe("document-review.zip");
  await page.screenshot({ path: "tmp/review-interface.png", fullPage: true });
});

test("PDF and raw Markdown can be imported through the review UI", async ({
  page,
}) => {
  await page.goto("/");
  await page
    .getByRole("button", { name: "Import document", exact: true })
    .click();
  await page.getByLabel("Document title").fill("Browser import verification");
  await page
    .getByText("Import an existing extraction (optional)", { exact: true })
    .click();
  const fixture = path.resolve("fixtures/dev/synthetic-contract-v1");
  await page
    .locator('input[name="pdf"]')
    .setInputFiles(path.join(fixture, "source.pdf"));
  await page
    .locator('input[name="markdown"]')
    .setInputFiles(path.join(fixture, "raw.md"));
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Import document", exact: true })
    .click();
  await expect(
    page.getByRole("heading", {
      name: "Browser import verification",
      exact: true,
    }),
  ).toBeVisible();
  await expect(page.getByRole("treeitem").first()).toBeVisible();
});

test("a PDF-only upload queues Markdown extraction and explains missing setup", async ({
  page,
}) => {
  await page.goto("/");
  await page
    .getByRole("button", { name: "Import document", exact: true })
    .click();
  await expect(
    page.getByText("Upload the original PDF.", { exact: false }),
  ).toBeVisible();
  await expect(
    page.getByText("Mistral performs PDF extraction through its hosted API."),
  ).toBeVisible();
  await expect(
    page
      .getByRole("dialog")
      .getByText("Extraction setup required", { exact: true }),
  ).toBeVisible();
  await page
    .locator('input[name="pdf"]')
    .setInputFiles(
      path.resolve("fixtures/dev/synthetic-contract-v1/source.pdf"),
    );
  const upload = page.waitForResponse(
    (response) =>
      response.url().endsWith("/api/documents") &&
      response.request().method() === "POST",
  );
  await page
    .getByRole("button", { name: "Upload and extract", exact: true })
    .click();
  const result = await (await upload).json();
  expect(result.extraction_run.mode).toBe("extraction");
  await expect(
    page.getByRole("heading", { name: "source", exact: true }).first(),
  ).toBeVisible();
  await expect(
    page.getByText(
      "Set MISTRAL_API_KEY on the backend to generate Markdown from the PDF.",
      { exact: true },
    ),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Export bundle" }),
  ).toBeDisabled();
  await expect(page.getByRole("button", { name: "Resume run" })).toBeVisible();
  await expect(page.locator(".review-status")).toHaveText(
    "Extraction setup required",
  );
  await expect(
    page.getByText(
      "Set MISTRAL_EXTRACTION_API_BASE_URL to the approved EU OCR endpoint.",
      {
        exact: true,
      },
    ),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Run correction", exact: true }),
  ).toBeDisabled();
});

test("headingless imports expose saved unresolved content", async ({
  page,
  request,
}) => {
  const fs = await import("node:fs/promises");
  const source = await fs.readFile(
    path.resolve("fixtures/dev/synthetic-contract-v1/source.pdf"),
  );
  const imported = await request.post("http://127.0.0.1:8001/api/documents", {
    multipart: {
      title: "Unresolved source verification",
      pdf: { name: "source.pdf", mimeType: "application/pdf", buffer: source },
      markdown: {
        name: "raw.md",
        mimeType: "text/markdown",
        buffer: Buffer.from("A standalone clause requiring review."),
      },
    },
  });
  expect(imported.ok()).toBe(true);
  const document = await imported.json();
  await page.goto("/");
  await page.getByLabel("WORKSPACE DOCUMENT").selectOption(document.id);
  await expect(
    page.getByText("A standalone clause requiring review.", { exact: true }),
  ).toBeVisible();
  await page.locator(".document-block").click();
  await expect(
    page.getByText("Source location unavailable", { exact: true }),
  ).toBeVisible();
  await expect(page.locator(".source-highlight")).toHaveCount(0);
  await expect(page.locator(".fixture-note")).toHaveCount(0);
});

test("switching documents clears the previous run while review data loads", async ({
  page,
  request,
}) => {
  const fs = await import("node:fs/promises");
  const imported = await request.post("http://127.0.0.1:8001/api/documents", {
    multipart: {
      title: "Document switch verification",
      pdf: {
        name: "source.pdf",
        mimeType: "application/pdf",
        buffer: await fs.readFile(
          path.resolve("fixtures/dev/synthetic-contract-v1/source.pdf"),
        ),
      },
      markdown: {
        name: "raw.md",
        mimeType: "text/markdown",
        buffer: Buffer.from("# Second contract\n\nA separate review document."),
      },
    },
  });
  expect(imported.ok()).toBe(true);
  const document = await imported.json();
  const previousRun = {
    id: "run_delayed_fixture",
    document_id: "doc_synthetic_msa_v1",
    profile_id: "qwen_local",
    mode: "model",
    status: "running",
    stage: "Correcting fixture",
    progress: 20,
    error: null,
    error_kind: null,
    spent_amount: "0",
    reserved_amount: "0",
    currency: "EUR",
    call_count: 0,
    elapsed_seconds: 0,
  };
  await page.route(
    "**/api/documents/doc_synthetic_msa_v1/usage",
    async (route) => {
      const response = await route.fetch();
      await route.fulfill({
        response,
        json: { ...(await response.json()), runs: [previousRun] },
      });
    },
  );
  await page.route("**/api/runs/run_delayed_fixture", (route) =>
    route.fulfill({ json: previousRun }),
  );
  let releaseUsage!: () => void;
  const usageGate = new Promise<void>((resolve) => {
    releaseUsage = resolve;
  });
  let usageRequested!: () => void;
  const usageStarted = new Promise<void>((resolve) => {
    usageRequested = resolve;
  });
  await page.route(`**/api/documents/${document.id}/usage`, async (route) => {
    usageRequested();
    await usageGate;
    await route.continue();
  });
  await page.goto("/");
  await expect(page.locator(".review-status")).toHaveText("Processing");
  await page.getByLabel("WORKSPACE DOCUMENT").selectOption(document.id);
  await usageStarted;
  try {
    await expect(page.locator(".review-status")).not.toHaveText("Processing");
  } finally {
    releaseUsage();
  }
  await expect(
    page.getByRole("heading", {
      name: "Document switch verification",
      exact: true,
    }),
  ).toBeVisible();
  await expect(page.locator(".review-status")).toHaveText(
    "Ready for correction",
  );
});

test("old extraction failures wait for current configuration before showing recovery", async ({
  page,
}) => {
  let releaseConfig!: () => void;
  const configReady = new Promise<void>((resolve) => {
    releaseConfig = resolve;
  });
  await page.route("**/api/config", async (route) => {
    const response = await route.fetch();
    const config = await response.json();
    await configReady;
    await route.fulfill({
      json: {
        ...config,
        extraction_backend: "docling",
        extraction_model: "Docling (local)",
        extraction_setup: { ready: true, issues: [] },
      },
    });
  });
  await page.goto("/");
  await page
    .getByRole("button", { name: "Import document", exact: true })
    .click();
  await page.locator('input[name="title"]').fill("Legacy extraction recovery");
  await page
    .locator('input[name="pdf"]')
    .setInputFiles(
      path.resolve("fixtures/dev/synthetic-contract-v1/source.pdf"),
    );
  await page
    .getByRole("button", { name: "Upload and extract", exact: true })
    .click();
  try {
    await expect(
      page.getByRole("button", { name: "Resume run" }),
    ).toBeVisible();
    await expect(
      page.getByText(
        "Connect to the backend to check the current extraction setup.",
      ),
    ).toBeVisible();
    await expect(
      page.getByText(
        "Set MISTRAL_API_KEY on the backend to generate Markdown from the PDF.",
        { exact: true },
      ),
    ).toHaveCount(0);
  } finally {
    releaseConfig();
  }
  await expect(
    page.getByText(
      "Local Docling extraction is ready. Resume this run to process your saved PDF locally.",
    ),
  ).toBeVisible();
  await expect(page.locator(".review-status")).toHaveText("Ready to resume");
  await expect(
    page.getByText(
      "Set MISTRAL_API_KEY on the backend to generate Markdown from the PDF.",
      { exact: true },
    ),
  ).toHaveCount(0);
});

test("opening import refreshes the configured extractor and identifies hosted providers", async ({
  page,
}) => {
  let localExtraction = false;
  await page.route("**/api/config", async (route) => {
    const response = await route.fetch();
    const config = await response.json();
    await route.fulfill({
      json: localExtraction
        ? {
            ...config,
            extraction_backend: "docling",
            extraction_model: "Docling (local)",
            extraction_setup: { ready: true, issues: [] },
          }
        : config,
    });
  });
  await page.goto("/");
  await expect(
    page.getByRole("option", { name: "qwen3:4b (local)", exact: true }),
  ).toHaveCount(1);
  await expect(
    page.getByRole("option", {
      name: "gpt-5.4-mini (API key required)",
      exact: true,
    }),
  ).toHaveCount(1);
  await expect(page.getByRole("option", { name: /mistral-large/ })).toHaveCount(
    0,
  );
  await expect(
    page.getByRole("combobox", { name: "Model provider" }),
  ).toHaveValue("openai");
  await page
    .getByRole("combobox", { name: "Correction mode" })
    .selectOption("extraction");
  await page
    .getByRole("combobox", { name: "Correction mode" })
    .selectOption("model");
  await expect(
    page.getByRole("combobox", { name: "Model provider" }),
  ).toHaveValue("openai");
  await page
    .getByRole("button", { name: "Import document", exact: true })
    .click();
  await expect(
    page.getByText("Mistral performs PDF extraction through its hosted API."),
  ).toBeVisible();
  await page.getByRole("button", { name: "Close import" }).click();

  localExtraction = true;
  await page
    .getByRole("button", { name: "Import document", exact: true })
    .click();
  await expect(
    page.getByText("Docling performs PDF extraction locally."),
  ).toBeVisible();
  await expect(
    page
      .getByRole("dialog")
      .getByText("Extraction setup required", { exact: true }),
  ).toHaveCount(0);
  await expect(
    page.getByRole("dialog").getByText("MISTRAL_API_KEY", { exact: false }),
  ).toHaveCount(0);
});

test("OpenAI correction explains its backend key requirement", async ({
  page,
}) => {
  await page.goto("/");
  await expect(
    page.getByRole("combobox", { name: "Model provider" }),
  ).toHaveValue("openai");
  await page
    .getByRole("button", { name: "Run correction", exact: true })
    .click();
  await expect(
    page.getByText("Set the backend environment variable OPENAI_API_KEY.", {
      exact: true,
    }),
  ).toBeVisible();
  await expect(page.locator(".review-status")).toHaveText("Processing failed");
});
