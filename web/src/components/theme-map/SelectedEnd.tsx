import { useState } from "react"
import { Link } from "@tanstack/react-router"
import { X } from "lucide-react"

import { Button } from "@/components/ui/button"
import { useNewTabProps } from "@/hooks/use-pointer-hover"
import { formatUtcDay } from "@/lib/dates"
import { describeEnd, themeKey, type ThemeMap } from "@/lib/theme-map"

const PAGE = 10

interface SelectedEndProps {
  map: ThemeMap
  selected: string
  name: string
  onSelect: (key: string | null) => void
}

/** The articles of the selected theme or publication and what they connect it with. */
export function SelectedEnd({ map, selected, name, onSelect }: SelectedEndProps) {
  const [shown, setShown] = useState(PAGE)
  const newTabProps = useNewTabProps()
  const { articles, themes, publications } = describeEnd(map, selected)

  return (
    <section aria-label={name} className="space-y-4 text-sm">
      <div className="flex items-start justify-between gap-2">
        <h2 className="text-lg font-semibold break-words">{name}</h2>
        <Button variant="ghost" size="icon" aria-label="Close" onClick={() => onSelect(null)}>
          <X className="size-4" />
        </Button>
      </div>
      <Ends title="Themes of the same articles" ends={themes} onSelect={onSelect} />
      <Ends title="Publications" ends={publications} onSelect={onSelect} />
      <div>
        <h3 className="font-medium">Articles ({articles.length})</h3>
        <ul className="divide-y">
          {articles.slice(0, shown).map((article) => (
            <li key={article.content_id} className="space-y-0.5 py-2">
              <Link
                to="/contents/$id"
                params={{ id: String(article.content_id) }}
                className="break-words underline"
                {...newTabProps}
              >
                {article.title}
              </Link>
              <p className="text-muted-foreground break-words">
                {[
                  formatUtcDay(article.published_on, "MMM d"),
                  article.publication,
                  article.mentioned_by.length > 0 &&
                    `mentioned by ${article.mentioned_by.join(", ")}`,
                  article.suggested.some((slug) => themeKey(slug) === selected) && "suggested",
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </p>
            </li>
          ))}
        </ul>
        {articles.length > shown && (
          <Button variant="outline" size="sm" onClick={() => setShown(shown + PAGE)}>
            Show more ({articles.length - shown} left)
          </Button>
        )}
      </div>
    </section>
  )
}

interface EndsProps {
  title: string
  ends: { name: string; key: string; count: number }[]
  onSelect: (key: string) => void
}

function Ends({ title, ends, onSelect }: EndsProps) {
  if (ends.length === 0) return null
  return (
    <div className="space-y-1">
      <h3 className="font-medium">{title}</h3>
      <ul className="flex flex-wrap gap-1.5">
        {ends.slice(0, 12).map(({ name, key, count }) => (
          <li key={key}>
            <Button
              variant="outline"
              size="sm"
              className="h-auto min-h-7 max-w-full py-1 text-left whitespace-normal"
              onClick={() => onSelect(key)}
            >
              {name} <span className="text-muted-foreground">{count}</span>
            </Button>
          </li>
        ))}
      </ul>
    </div>
  )
}
