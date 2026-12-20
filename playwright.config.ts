import { defineConfig } from "@playwright/test";

const python =
  process.env.PYTHON_EXECUTABLE ||
  (process.platform === "win32" ? ".venv/Scripts/python.exe" : "python");
export default defineConfig({
  testDir: "tests/e2e",
  timeout: 45_000,
  fullyParallel: false,
  workers: 1,
  outputDir: "test-results",
  use: {
    baseURL: "http://127.0.0.1:5174",
    viewport: { width: 1512, height: 982 },
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
  },
  webServer: [
    {
      command: `"${python}" -m uvicorn agentic_doc_correction.api:app --app-dir src --port 8001`,
      url: "http://127.0.0.1:8001/api/health",
      reuseExistingServer: !process.env.CI,
      env: {
        DATABASE_URL: "sqlite:///./tmp/browser-review.db",
        ARTIFACT_ROOT: "./tmp/browser-artifacts",
        JOB_BACKEND: "thread",
        SEED_FIXTURE: "true",
        APP_ACCESS_TOKEN: "",
        MODEL_PROFILE: "openai",
        OPENAI_API_KEY: "",
        OPENAI_API_BASE_URL: "https://api.openai.com/v1",
        DOCUMENT_BUDGET_CURRENCY: "USD",
        EXTRACTION_BACKEND: "mistral",
        MISTRAL_API_KEY: "",
        MISTRAL_API_BASE_URL: "",
        MISTRAL_EXTRACTION_API_BASE_URL: "",
        DEEPSEEK_API_KEY: "",
      },
    },
    {
      command: "npm run dev --workspace apps/review -- --port 5174",
      url: "http://127.0.0.1:5174",
      reuseExistingServer: !process.env.CI,
      env: { API_PROXY_TARGET: "http://127.0.0.1:8001" },
    },
  ],
});
