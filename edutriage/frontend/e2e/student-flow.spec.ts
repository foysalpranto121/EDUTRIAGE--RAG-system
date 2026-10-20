import { expect, test } from "@playwright/test";

/**
 * The student flow: log in, ask a question, read the answer and open the
 * passage a citation points at.
 */
test("a student asks a question and opens the passage behind the citation", async ({ page }) => {
  await page.goto("/login");

  // Log in as the demo student.
  await page.getByLabel("Email").fill("student@edutriage.dev");
  await page.locator("#password").fill("demo1234");
  await page.getByRole("button", { name: "Log in" }).click();

  await expect(page).toHaveURL(/\/ask/);

  // The scope selector picks the first ready textbook and its last chapter.
  const chapter = page.getByLabel("Studied up to");
  await expect(chapter).toBeEnabled();

  // Ask a question the first textbook can answer.
  const composer = page.locator("#composer");
  await composer.fill("Why do plants need sunlight?");
  await page.getByRole("button", { name: "Send question" }).click();

  // The answer card arrives with the citation.
  const citation = page.getByRole("button", { name: /^Open source 1/ }).first();
  await expect(citation).toBeVisible({ timeout: 30_000 });

  // The answer names a source.
  await expect(page.getByText("Sources")).toBeVisible();

  // Opening the citation shows the textbook passage in the drawer.
  await citation.click();
  const drawer = page.getByRole("dialog");
  await expect(drawer).toBeVisible();
  await expect(drawer).toContainText(/Source 1/);
  await expect(drawer.getByText(/Chapter \d+/)).toBeVisible();
});
