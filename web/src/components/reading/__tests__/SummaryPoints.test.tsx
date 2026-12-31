import { render, screen } from "@testing-library/react"
import { describe, expect, it } from "vitest"

import { SummaryPoints } from "@/components/reading/SummaryPoints"
import { pointsHeading } from "@/lib/summary-points"

describe("SummaryPoints", () => {
  it("shows every entry in order, with who said it and its themes", () => {
    render(
      <SummaryPoints
        points={[
          { title: "Agents get budgets", detail: "They buy.", who: "Ada, Acme", themes: ["Agents"] },
          { title: "Voice wins", detail: "", who: null, themes: [] },
        ]}
      />
    )

    const [first, second] = screen.getAllByRole("listitem")
    expect(first.textContent).toBe("Agents get budgets · Ada, AcmeThey buy.Agents")
    expect(second.textContent).toBe("Voice wins")
  })

  it("links a news item to its source", () => {
    const point = { title: "New model", detail: "", who: null, themes: [], url: "https://a.example/x" }
    render(<SummaryPoints points={[point]} />)
    expect(screen.getByRole("link", { name: "New model" }).getAttribute("href")).toBe(point.url)
  })

  it("can leave out the themes", () => {
    const point = { title: "Voice wins", detail: "", who: null, themes: ["Voice"] }
    render(<SummaryPoints points={[point]} showThemes={false} />)
    expect(screen.getByRole("listitem").textContent).toBe("Voice wins")
  })

  it("names the list after the structure of the article", () => {
    expect(pointsHeading("ideas")).toBe("Ideas")
    expect(pointsHeading("news")).toBe("News Items")
    expect(pointsHeading("points")).toBe("Main Points")
    expect(pointsHeading(null)).toBe("Main Points")
  })
})
