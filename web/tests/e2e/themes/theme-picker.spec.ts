/** Finding a theme by typing, on /theme-questions and /theme-matches */

import type { Page } from "@playwright/test"

import { test, expect } from "../fixtures"

const theme = (slug: string, name: string, other_names: string[] = []) => ({
  slug, name, other_names, definition: `About ${name}`, status: "active", group_id: 2, mention_count: 0,
})

const many = Array.from({ length: 40 }, (_, i) => theme(`filler-${i}`, `Filler ${i}`))

const LIST = {
  areas: [{ id: 1, name: "AI", groups: [{ id: 2, name: "Building", themes: [
    ...many,
    theme("agent-memory", "Agent Memory"),
    theme("retrieval", "Retrieval", ["RAG"]),
    theme("evaluation", "Evaluation"),
  ] }] }],
  ungrouped: [],
  proposed_count: 0,
}

const question = (id: number, more: object) => ({
  id, theme: null, name: null, drawn: true, answer: null, answer_theme: null, ...more,
})

async function openQuestions(page: Page) {
  const sent: unknown[] = []
  await page.route("**/api/v1/kb/theme-list", (route) => route.fulfill({ json: LIST }))
  await page.route("**/api/v1/kb/theme-questions**", (route) => route.fulfill({ json: {
    articles: [{
      content_id: 1, title: "An article", publication: null, executive_summary: "Text",
      structure: null, points: [], insights: [], fitting: [12],
      questions: [
        question(11, { name: "memory layers" }),
        question(12, { theme: { slug: "evaluation", name: "Evaluation", definition: null }, answer: "yes" }),
      ],
    }],
    total: 2, answered: 1, all_suggested: true,
  } }))
  await page.route("**/api/v1/kb/theme-questions/**", (route) => {
    sent.push(route.request().postDataJSON())
    return route.fulfill({ status: 204 })
  })
  await page.goto("/theme-questions")
  return sent
}

test.beforeEach(async ({ apiMocks }) => {
  await apiMocks.mockAllDefaults()
})

test("adds a theme found by its other name", async ({ page }) => {
  const sent = await openQuestions(page)
  const field = page.getByRole("combobox", { name: "Add a theme that is missing" })
  await field.click()
  await expect(page.getByRole("option")).toHaveCount(42) // All but the one that fits already
  await field.fill("rag")
  await expect(page.getByRole("option")).toHaveCount(1)
  await page.getByRole("option", { name: "Retrieval" }).click()
  await expect(page.getByRole("listbox")).toBeHidden()
  await expect(field).toHaveValue("")
  expect(sent).toEqual([{ theme: "retrieval" }])

  await field.fill("evaluation")
  await expect(page.getByText("No other theme found")).toBeVisible()
  await page.getByRole("heading", { name: "An article" }).click()
  await expect(page.getByText("No other theme found")).toBeHidden()
})

test("answers which theme a name means, with the keyboard", async ({ page }) => {
  const sent = await openQuestions(page)
  const field = page.getByRole("combobox", { name: "memory layers" })
  await field.fill("mem")
  // Enter that only confirms the text of an input method
  await field.dispatchEvent("keydown", { key: "Enter", isComposing: true })
  await expect(page.getByRole("option")).toHaveCount(1)
  await field.press("Enter")
  await expect(field).toHaveValue("Agent Memory")
  expect(sent).toEqual([{ answer: "theme", theme: "agent-memory" }])

  await field.press("ArrowUp")
  await expect(page.getByRole("option")).toHaveCount(43)
  await field.press("ArrowUp")
  await expect(page.getByRole("option", { selected: true })).toHaveText(/Evaluation/)
  await expect(page.getByRole("option", { selected: true })).toBeInViewport()
  await field.selectText()
  await field.pressSequentially("fill")
  await expect(page.getByRole("option", { selected: true })).toHaveText(/Filler 0/)
  await expect(page.getByRole("option", { selected: true })).toBeInViewport()
  await field.press("Escape")
  await expect(page.getByRole("listbox")).toBeHidden()
  await expect(field).toHaveValue("Agent Memory")
})

test("adds a missing theme under Theme Matches", async ({ page }) => {
  const sent: unknown[] = []
  await page.route("**/api/v1/kb/theme-list", (route) => route.fulfill({ json: LIST }))
  await page.route("**/api/v1/kb/theme-matches*", (route) => route.fulfill({ json: {
    articles: [{
      content_id: 1, title: "An article", publication: null, summary: "Text", mentioned_by: [],
      state: "matched",
      themes: [{ slug: "evaluation", name: "Evaluation", probability: 0.5, state: "unsure" }],
    }],
    websites: [], compared: true,
  } }))
  await page.route("**/api/v1/kb/theme-matches/*", (route) => {
    sent.push(route.request().postDataJSON())
    return route.fulfill({ status: 204 })
  })
  await page.goto("/theme-matches")
  const field = page.getByRole("combobox", { name: "Add a missing theme to An article" })
  await field.fill("agent mem")
  await page.getByRole("option", { name: "Agent Memory" }).click()
  await expect(page.getByRole("group", { name: "Agent Memory" })).toBeVisible()
  expect(sent).toEqual([{ themes: ["agent-memory"], decision: "accepted" }])
})
