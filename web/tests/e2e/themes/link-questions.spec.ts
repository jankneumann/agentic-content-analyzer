/** How pairs of articles are linked, on /link-questions */

import { test, expect } from "../fixtures"

const article = (content_id: number, published_on: string) => ({
  content_id,
  title: `Article ${content_id}`,
  publication: "Daily News",
  published_on,
  executive_summary: `What article ${content_id} says.`,
  structure: "one_argument",
  points: [{ title: "A point", detail: "Its detail", who: null, url: null, themes: ["Agents"] }],
})

const pair = (id: number) => ({
  id,
  older: article(10 * id, "2026-12-08"),
  newer: article(10 * id + 1, "2026-12-09"),
  links: null as string[] | null,
  answered: false,
})

test("answers pairs one after another", async ({ apiMocks, page }) => {
  await apiMocks.mockAllDefaults()
  const pairs = [pair(1), pair(2), pair(3)]
  const sent: unknown[] = []
  await page.route("**/api/v1/kb/link-questions", (route) =>
    route.fulfill({ json: { pairs, total: 3, answered: 0 } })
  )
  await page.route("**/api/v1/kb/link-questions/*", (route) => {
    sent.push([new URL(route.request().url()).pathname.split("/").pop(), route.request().postDataJSON()])
    return route.fulfill({ status: 204 })
  })

  await page.goto("/link-questions")
  const older = page.getByRole("article", { name: "Older article" })
  await expect(older.getByRole("heading", { name: "Article 10" })).toBeVisible()
  await older.getByText("(1)").click()
  await expect(older.getByText("Its detail")).toBeVisible()
  await expect(older.getByText("Agents")).toBeHidden()

  await page.getByLabel("Same news").click()
  await page.getByLabel("They contradict each other").click()
  await page.getByRole("button", { name: "Save" }).click()

  await expect(page.getByText("1 of 3 pairs answered")).toBeVisible()
  await expect(older.getByRole("heading", { name: "Article 20" })).toBeVisible()
  await expect(page.getByLabel("Same news")).not.toBeChecked()
  await page.getByRole("button", { name: "No link" }).click()
  await expect(older.getByRole("heading", { name: "Article 30" })).toBeVisible()
  await page.getByRole("button", { name: "Not sure" }).click()
  await expect(page.getByText("All 3 pairs answered.")).toBeVisible()
  await expect(page.getByText("Your answer: Not sure")).toBeVisible()
  expect(sent).toEqual([
    ["1", { links: ["same_news", "contradicts"] }],
    ["2", { links: [] }],
    ["3", { links: null }],
  ])

  await page.getByRole("button", { name: "Previous pair" }).click()
  await expect(page.getByText("Your answer: No link")).toBeVisible()
})

test("prepares pairs", async ({ apiMocks, page }) => {
  await apiMocks.mockAllDefaults()
  let pairs: unknown[] = []
  await page.route("**/api/v1/kb/link-questions", (route) =>
    route.fulfill({ json: { pairs, total: pairs.length, answered: 0 } })
  )
  await page.route("**/api/v1/kb/link-questions/prepare", (route) => {
    pairs = [pair(1)]
    return route.fulfill({ json: { pairs: 1 } })
  })
  await page.goto("/link-questions")
  await page.getByRole("button", { name: "Prepare pairs" }).click()
  await expect(page.getByText("0 of 1 pairs answered")).toBeVisible()
})
