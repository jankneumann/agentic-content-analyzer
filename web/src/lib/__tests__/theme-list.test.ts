import { describe, expect, it } from "vitest"

import type { ListedTheme, ThemeList } from "@/lib/api/theme-list"
import { changedFields, filterThemeList, findThemes, themeOptions, toThemeForm } from "@/lib/theme-list"

const theme = (name: string, more: Partial<ListedTheme> = {}): ListedTheme => ({
  slug: name.toLowerCase(),
  name,
  definition: null,
  status: "active",
  group_id: 2,
  other_names: [],
  mention_count: 0,
  ...more,
})

const list: ThemeList = {
  areas: [
    { id: 1, name: "AI", groups: [
      { id: 2, name: "Agents", themes: [theme("Evaluation"), theme("Bots", { other_names: ["Agentic AI"] })] },
      { id: 3, name: "Empty", themes: [] },
    ] },
    { id: 4, name: "Security", groups: [{ id: 5, name: "Attacks", themes: [theme("Injection")] }] },
  ],
  ungrouped: [theme("Loose", { definition: "Uses agentic tools" })],
  proposed_count: 0,
}

describe("filterThemeList", () => {
  it("keeps everything without a text, also empty groups", () => {
    expect(filterThemeList(list, "  ")).toBe(list)
  })
  it("finds other names and definitions and leaves out empty parts", () => {
    const found = filterThemeList(list, "AGENTIC")
    expect(found.areas.map((a) => a.groups.map((g) => g.themes.map((t) => t.name)))).toEqual([[["Bots"]]])
    expect(found.ungrouped).toHaveLength(1)
  })
})

describe("findThemes", () => {
  const themes = themeOptions({
    ...list,
    ungrouped: [
      theme("Storage"),
      theme("Retrieval", { other_names: ["RAG"] }),
      theme("Multi-Agent Systems", { definition: "Several agents share a task" }),
      theme("Ragged Arrays"),
      theme("Waiting", { status: "proposed" }),
    ],
  })
  const names = (text: string) =>
    findThemes(themes, text).flatMap((group) => group.options.map((option) => option.label))

  it("offers all approved themes by group without a text", () => {
    expect(findThemes(themes, " ").map((group) => group.label)).toEqual([
      "Agents", "Attacks", "Not grouped yet",
    ])
    expect(names("")).not.toContain("Waiting")
  })
  it("puts names before other names, and those before the rest", () => {
    expect(names("rag")).toEqual(["Ragged Arrays", "Retrieval", "Storage"])
    expect(findThemes(themes, "rag")[0].options[1].hint).toBe("Also called RAG")
  })
  it("finds the words in any order, also unfinished", () => {
    expect(names("sys multi agent")).toEqual(["Multi-Agent Systems"])
    expect(names("share task")).toEqual(["Multi-Agent Systems"])
    expect(names("nothing like this")).toEqual([])
  })
})

describe("changedFields", () => {
  const before = toThemeForm(theme("Bots", { definition: "d", other_names: ["A", "B"] }))
  it("is empty without a change", () => {
    expect(changedFields(before, { ...before })).toEqual({})
  })
  it("contains only what differs", () => {
    expect(changedFields(before, { ...before, name: " Robots " })).toEqual({ name: "Robots" })
    expect(changedFields(before, { ...before, groupId: "", definition: " " })).toEqual({
      group_id: null,
      definition: null,
    })
    expect(changedFields(before, { ...before, otherNames: "A\n\n C \n" })).toEqual({
      other_names: ["A", "C"],
    })
  })
})
