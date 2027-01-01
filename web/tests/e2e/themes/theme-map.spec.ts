/** The map of the reader's themes on /themes */

import { test, expect } from "../fixtures"

const THEMES = [
  { slug: "agents", name: "AI agents", area: "AI Engineering" },
  { slug: "evals", name: "Evaluating models", area: "AI Engineering" },
  { slug: "chips", name: "Chips", area: "Infrastructure" },
]

const article = (content_id: number, values: object) => ({
  content_id,
  title: `Article ${content_id}`,
  publication: "Daily News",
  published_on: "2026-12-08",
  mentioned_by: [],
  themes: [],
  suggested: [],
  ...values,
})

const MAP = {
  start: "2026-12-07",
  weeks: 12,
  themes: THEMES,
  articles: [
    article(1, { themes: ["agents", "evals"], mentioned_by: ["The Roundup"] }),
    article(2, { themes: ["agents"], suggested: ["chips"], published_on: "2026-12-15" }),
  ],
  single_articles: 5,
  not_matched: 1,
  hidden: 2,
  compared: false,
}

test.beforeEach(async ({ apiMocks, page }) => {
  await apiMocks.mockAllDefaults()
  await page.route("**/api/v1/kb/theme-map*", (route) => route.fulfill({ json: MAP }))
})

test("shows the themes and the articles of a selected one", async ({ page }) => {
  await page.goto("/themes")
  await expect(page.getByText("2 of 5 articles have a theme here.")).toBeVisible()

  await page.getByRole("button", { name: "AI agents, 2 articles" }).press("Enter")
  const details = page.getByRole("region", { name: "AI agents" })
  await expect(details.getByRole("link", { name: "Article 1" })).toBeVisible()
  await expect(details.getByText("mentioned by The Roundup")).toBeVisible()
  await expect(page).toHaveURL(/theme=agents/)

  await details.getByRole("button", { name: "Chips 1" }).click()
  const chips = page.getByRole("region", { name: "Chips" })
  await expect(chips.getByText("suggested")).toBeVisible()

  await page.reload()
  await expect(chips).toBeVisible()
  await chips.getByRole("button", { name: "Close" }).click()
  await expect(chips).toBeHidden()
})

test("counts articles by week", async ({ page }) => {
  await page.goto("/themes")
  const row = page.getByRole("row", { name: /AI agents/ })
  await expect(row.getByRole("cell").first()).toHaveText("1")
  await expect(row.getByRole("cell").last()).toHaveText("2")
})

test("leaves out suggestions and adds publications", async ({ page }) => {
  await page.goto("/themes")
  await page.getByLabel("Include likely themes").click()
  await expect(page.getByRole("button", { name: "Chips, 1 article" })).toBeHidden()
  await page.getByLabel("Show publications").click()
  await page.getByLabel("Period").selectOption("26")
  await expect(page.getByLabel("Include likely themes")).not.toBeChecked()
  await page.getByRole("button", { name: "Daily News, 2 articles" }).press("Enter")
  await expect(page.getByRole("region", { name: "Daily News" })).toBeVisible()
})

test("points to the theme list if there is none", async ({ page }) => {
  await page.route("**/api/v1/kb/theme-map*", (route) =>
    route.fulfill({ json: { ...MAP, themes: [], articles: [] } })
  )
  await page.goto("/themes")
  await expect(page.getByText("You have no approved theme list yet")).toBeVisible()
  await page.getByRole("link", { name: "Analyses" }).click()
  await expect(page.getByText("Total Themes")).toBeVisible()
})
