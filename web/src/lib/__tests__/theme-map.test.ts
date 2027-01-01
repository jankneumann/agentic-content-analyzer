import { describe, expect, it } from "vitest"

import type { MapArticle, ThemeMapData } from "@/lib/api/theme-map"
import { buildThemeMap, describeEnd, mapAreas, weekStarts } from "@/lib/theme-map"

let id = 0
const article = (values: Partial<MapArticle>): MapArticle => ({
  content_id: ++id,
  title: `Article ${id}`,
  publication: "Daily",
  published_on: "2026-12-08",
  mentioned_by: [],
  themes: [],
  suggested: [],
  ...values,
})

const data = (articles: MapArticle[]): ThemeMapData => ({
  start: "2026-12-07",
  weeks: 2,
  themes: [
    { slug: "agents", name: "Agents", area: "AI" },
    { slug: "chips", name: "Chips", area: "Hardware" },
    { slug: "robots", name: "Robots", area: null },
  ],
  articles,
  single_articles: articles.length,
  not_matched: 0,
  hidden: 0,
  compared: true,
})

const ALL = { suggested: true, publications: false, area: "" }

describe("buildThemeMap", () => {
  const articles = [
    article({ themes: ["agents"], suggested: ["chips"] }),
    article({ themes: ["agents"], published_on: "2026-12-13" }),
    article({ themes: ["agents"], published_on: "2026-12-14", publication: "Weekly" }),
    article({ suggested: ["robots"] }),
  ]

  it("counts the articles of each theme by week, most frequent first", () => {
    const { themes } = buildThemeMap(data(articles), ALL)
    expect(themes.map(({ name, weekly, total }) => [name, weekly, total])).toEqual([
      ["Agents", [2, 1], 3],
      ["Chips", [1, 0], 1],
      ["Robots", [1, 0], 1],
    ])
  })

  it("leaves out suggestions and articles with nothing else", () => {
    const map = buildThemeMap(data(articles), { ...ALL, suggested: false })
    expect(map.themes.map(({ name }) => name)).toEqual(["Agents"])
    expect(map.articles).toHaveLength(3)
    expect(map.connections).toEqual([])
  })

  it("keeps one area only", () => {
    const names = (area: string) =>
      buildThemeMap(data(articles), { ...ALL, area }).themes.map(({ name }) => name)
    expect(names("Hardware")).toEqual(["Chips"])
    expect(names("Not grouped yet")).toEqual(["Robots"])
  })

  it("connects themes and publications by the articles they share", () => {
    const { connections, publications } = buildThemeMap(data(articles), {
      ...ALL,
      publications: true,
    })
    expect(publications).toEqual([{ name: "Daily", total: 3 }, { name: "Weekly", total: 1 }])
    const shared = Object.fromEntries(
      connections.map(({ ends, articles }) => [ends.join(" "), articles])
    )
    expect(shared).toEqual({
      "publication:Daily theme:agents": 2,
      "publication:Daily theme:chips": 1,
      "publication:Daily theme:robots": 1,
      "publication:Weekly theme:agents": 1,
      "theme:agents theme:chips": 1,
    })
  })

  it("draws only the strongest connections", () => {
    const slugs = Array.from({ length: 12 }, (_, index) => `t${index}`)
    const everywhere = data([article({ themes: slugs })])
    everywhere.themes = slugs.map((slug) => ({ slug, name: slug, area: null }))
    const { connections } = buildThemeMap(everywhere, ALL)
    expect(connections.length).toBeLessThanOrEqual(36) // Of 66
    for (const slug of slugs) {
      const own = connections.filter(({ ends }) => ends.includes(`theme:${slug}`))
      expect(own.length).toBeGreaterThanOrEqual(3)
    }
  })
})

it("describes a theme by its articles", () => {
  const map = buildThemeMap(
    data([
      article({ title: "Old", themes: ["agents", "chips"] }),
      article({ title: "New", themes: ["agents"], published_on: "2026-12-15" }),
      article({ themes: ["robots"] }),
    ]),
    ALL
  )
  const { articles, themes, publications } = describeEnd(map, "theme:agents")
  expect(articles.map(({ title }) => title)).toEqual(["New", "Old"])
  expect(themes).toEqual([{ name: "Chips", key: "theme:chips", count: 1 }])
  expect(publications).toEqual([{ name: "Daily", key: "publication:Daily", count: 2 }])
  expect(describeEnd(map, "publication:Daily").articles).toHaveLength(3)
})

it("gives areas their colors by the order of the list", () => {
  expect(mapAreas(data([]).themes)).toEqual([
    { name: "AI", color: "var(--series-1)" },
    { name: "Hardware", color: "var(--series-2)" },
    { name: "Not grouped yet", color: "var(--muted-foreground)" },
  ])
})

it("lists the Mondays of the period", () => {
  expect(weekStarts("2026-12-28", 2)).toEqual(["2026-12-28", "2027-01-04"])
})
