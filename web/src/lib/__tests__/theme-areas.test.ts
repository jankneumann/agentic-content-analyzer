import { describe, expect, it } from "vitest"

import { themeAreas } from "@/lib/theme-areas"
import type { ThemeData } from "@/types/theme"

const theme = (values: Partial<ThemeData>) => ({ category: "ml_ai", ...values }) as ThemeData

describe("themeAreas", () => {
  it("uses the areas of the list, and says which themes have none", () => {
    const themes = [
      theme({ on_list: false }),
      theme({ on_list: true, area: null }),
      theme({ on_list: true, area: "Data" }),
      theme({ on_list: true, area: "AI Engineering" }),
    ]
    const areas = themeAreas(themes)

    expect(themes.map(areas.of)).toEqual([
      "Not on your list",
      "Not grouped yet",
      "Data",
      "AI Engineering",
    ])
    expect(areas.names).toEqual(["AI Engineering", "Data", "Not grouped yet", "Not on your list"])
    expect(areas.color("Not on your list")).toBe(areas.color("Not grouped yet"))
    expect(areas.color("Data")).not.toBe(areas.color("AI Engineering"))
  })

  it("doesn't fall back to categories when no theme is on the list", () => {
    expect(themeAreas([theme({ on_list: false })]).names).toEqual(["Not on your list"])
  })

  it("keeps the categories of analyses without a list", () => {
    const areas = themeAreas([theme({}), theme({ on_list: null, category: "other" })])
    expect(areas.names).toEqual(["ML / AI", "Other"])
  })
})
