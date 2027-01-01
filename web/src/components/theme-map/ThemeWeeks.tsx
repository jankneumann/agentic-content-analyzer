import { useState } from "react"

import { Button } from "@/components/ui/button"
import { formatUtcDay } from "@/lib/dates"
import { themeKey, weekStarts, type ThemeMap } from "@/lib/theme-map"

const FIRST = 15

interface ThemeWeeksProps {
  map: ThemeMap
  start: string
  weeks: number
  selected: string | null
  onSelect: (key: string | null) => void
}

/** How many articles each theme got in each week. */
export function ThemeWeeks({ map, start, weeks, selected, onSelect }: ThemeWeeksProps) {
  const [all, setAll] = useState(false)
  const most = Math.max(1, ...map.themes.flatMap((theme) => theme.weekly))
  const starts = weekStarts(start, weeks)
  const rows = map.themes.filter(
    (theme, index) => all || index < FIRST || themeKey(theme.slug) === selected
  )

  return (
    <div className="space-y-3">
      <div className="overflow-x-auto">
        <table className="w-full border-separate border-spacing-0.5 text-sm">
          <thead>
            <tr className="text-muted-foreground text-xs">
              <th scope="col" className="bg-card sticky left-0 text-left font-normal">
                Week from
              </th>
              {starts.map((day) => (
                <th key={day} scope="col" className="min-w-9 font-normal whitespace-nowrap">
                  {formatUtcDay(day, "MMM d")}
                </th>
              ))}
              <th scope="col" className="pl-2 text-right font-normal">All</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((theme) => {
              const key = themeKey(theme.slug)
              return (
                <tr key={key}>
                  <th scope="row" className="bg-card sticky left-0 text-left font-normal">
                    <button
                      type="button"
                      aria-pressed={key === selected}
                      onClick={() => onSelect(key === selected ? null : key)}
                      className="block w-32 truncate py-1 text-left hover:underline aria-pressed:font-semibold sm:w-52"
                      title={theme.name}
                    >
                      {theme.name}
                    </button>
                  </th>
                  {theme.weekly.map((articles, week) => (
                    <td
                      key={week}
                      className="rounded-sm text-center tabular-nums"
                      style={{
                        background: articles
                          ? `color-mix(in oklab, var(--series-1) ${15 + (55 * articles) / most}%, var(--card))`
                          : "color-mix(in oklab, var(--muted) 50%, var(--card))",
                      }}
                    >
                      {articles || <span className="sr-only">0</span>}
                    </td>
                  ))}
                  <td className="pl-2 text-right tabular-nums">{theme.total}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      {map.themes.length > FIRST && (
        <Button variant="outline" size="sm" onClick={() => setAll(!all)}>
          {all ? "Show fewer" : `Show all ${map.themes.length} themes`}
        </Button>
      )}
    </div>
  )
}
