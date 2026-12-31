import { NativeSelect } from "@/components/theme-list/NativeSelect"
import { Button } from "@/components/ui/button"
import type { ArticleThemes, ThemeDecision } from "@/lib/api/theme-matches"
import type { ThemeOptions } from "@/lib/theme-list"
import { describeTheme, unsureThemes, type ChosenTheme } from "@/lib/theme-matches"

const DECISIONS: [ThemeDecision, string][] = [["accepted", "Fits"], ["rejected", "Doesn't fit"]]

interface ThemeEditorProps {
  /** Of the article */
  id: number
  title: string
  article: ArticleThemes
  /** All themes on the list, to add one that is missing */
  options: ThemeOptions
  onDecide: (themes: ChosenTheme[], decision: ThemeDecision) => void
}

/** The suggested themes of an article, each with the reader's decision */
export function ThemeEditor({ id, title, article, options, onDecide }: ThemeEditorProps) {
  const unsure = unsureThemes(article)
  const known = new Set(article.themes.map((theme) => theme.slug))
  const missing = options.map((group) => ({
    ...group,
    options: group.options.filter((option) => !known.has(option.value)),
  }))
  const add = (slug: string) => {
    const option = missing.flatMap((group) => group.options).find((o) => o.value === slug)
    if (option) onDecide([{ slug, name: option.label }], "accepted")
  }

  return (
    <div className="space-y-3">
      {article.themes.length > 0 && (
        <ul className="divide-y border-y">
          {article.themes.map((theme) => (
            <li
              key={theme.slug}
              role="group"
              aria-label={theme.name}
              className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 py-2"
            >
              <div className="min-w-0">
                <p className="font-medium break-words">{theme.name}</p>
                <p className="text-muted-foreground text-sm">{describeTheme(theme)}</p>
              </div>
              <div className="flex shrink-0 gap-2">
                {DECISIONS.map(([decision, label]) => (
                  <Button
                    key={decision}
                    size="sm"
                    variant={theme.state === decision ? "default" : "outline"}
                    aria-pressed={theme.state === decision}
                    onClick={() => onDecide([theme], decision)}
                  >
                    {label}
                  </Button>
                ))}
              </div>
            </li>
          ))}
        </ul>
      )}
      <div className="flex flex-col gap-2 sm:flex-row">
        {unsure.length > 1 && (
          <Button variant="outline" onClick={() => onDecide(unsure, "rejected")}>
            The remaining {unsure.length} don't fit
          </Button>
        )}
        <div className="min-w-0 sm:w-72">
          <NativeSelect
            id={`add-theme-${id}`}
            label={`Add a missing theme to ${title}`}
            value=""
            onChange={add}
            empty="Add a missing theme"
            groups={missing}
          />
        </div>
      </div>
    </div>
  )
}
