import { expect, test } from "@playwright/test";
import path from "node:path";

const SCREENSHOT_DIR = path.resolve(__dirname, "../../../docs/screenshots");
const SAMPLE_PDF = path.resolve(__dirname, "../../../backend/tests/fixtures/sample_invoice.pdf");

test("e2e smoke: upload -> processing -> review -> correct -> search", async ({ page }) => {
  // 1. Upload page
  await page.goto("/");
  await expect(page.getByText("Upload Invoices")).toBeVisible();

  const fileInput = page.locator('input[type="file"]');
  await fileInput.setInputFiles(SAMPLE_PDF);
  await expect(page.getByText("sample_invoice.pdf")).toBeVisible();

  // Wait for Inspect link and capture Upload screenshot
  const inspectLink = page.getByRole("link", { name: "Inspect" }).first();
  await expect(inspectLink).toBeVisible();
  await page.waitForTimeout(1000);
  await page.screenshot({ path: path.join(SCREENSHOT_DIR, "upload.png"), fullPage: true });

  // 2. Documents list with polling until terminal state
  await page.getByRole("link", { name: "Documents", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Documents" })).toBeVisible();

  await expect(async () => {
    const badge = page.locator("tbody tr").first().locator("span").first();
    const txt = (await badge.innerText()).toLowerCase();
    expect(["completed", "needs review"]).toContain(txt);
  }).toPass({ timeout: 60_000, intervals: [1500] });

  await page.screenshot({ path: path.join(SCREENSHOT_DIR, "documents.png"), fullPage: true });

  // 3. Detail & Review -> edit Customer Name and Save Corrections
  await page.locator("tbody tr").first().getByRole("link", { name: "Review" }).click();
  await expect(page.getByLabel("Supplier Name")).toBeVisible();

  const customerInput = page.getByLabel("Customer Name");
  await customerInput.fill("CareGuide Health Systems Verified");
  await page.getByRole("button", { name: "Save Corrections" }).click();
  await expect(page.getByText(/Saved extraction v2/)).toBeVisible();

  await page.screenshot({ path: path.join(SCREENSHOT_DIR, "review.png"), fullPage: true });

  // 4. Search page
  await page.getByRole("link", { name: "Search", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Search Invoices" })).toBeVisible();
  await page.getByLabel("Search query").fill("Acme Medical Surgical Gloves");
  await page.getByRole("button", { name: "Search" }).click();

  await expect(page.getByText("sample_invoice.pdf").first()).toBeVisible();
  await page.screenshot({ path: path.join(SCREENSHOT_DIR, "search.png"), fullPage: true });
});
