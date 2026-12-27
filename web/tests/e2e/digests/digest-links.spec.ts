/**
 * Digest Link Tests
 *
 * Citations and sources in a digest lead to article summaries, and each
 * source leads back to the sections that cite it.
 */

import { test, expect } from "../fixtures"

test.describe("Digest links", () => {
  test.beforeEach(async ({ apiMocks, page }) => {
    await apiMocks.mockAllDefaults()
    await apiMocks.mockDigestDetail()
    await apiMocks.mockSummaryDetail()
    await page.goto("/digests/1")
  })

  test("previews a citation and opens its summary", async ({ page, context }) => {
    const canHover = await page.evaluate(
      () => matchMedia("(hover: hover) and (pointer: fine)").matches
    )
    const citation = page.getByRole("link", { name: "Source 160" }).first()
    const preview = page.getByLabel("Summary preview")

    if (canHover) await citation.hover()
    else await citation.tap()
    await expect(preview.getByText(/OpenAI announced GPT-5/)).toBeVisible()
    await expect(page).toHaveURL(/\/digests\/1$/)

    if (canHover) {
      const [summaryTab] = await Promise.all([
        context.waitForEvent("page"),
        citation.click(),
      ])
      await expect(summaryTab).toHaveURL(/\/summaries\/160$/)
    } else {
      await preview.getByRole("link", { name: "Open summary" }).tap()
      await expect(page).toHaveURL(/\/summaries\/160$/)
      await expect(
        page.getByRole("heading", { name: "AI Weekly: GPT-5 Announced" })
      ).toBeVisible()
    }
  })

  test("a source leads back to a section, even a collapsed one", async ({ page }) => {
    await page.getByRole("button", { name: "Technical (1)" }).click()
    const section = page.getByRole("heading", {
      name: "Mixture-of-Experts Architecture",
    })
    await expect(section).toHaveCount(0)

    await page
      .getByRole("button", { name: "Technical: Mixture-of-Experts Architecture" })
      .click()
    await expect(section).toBeInViewport()
  })
})
