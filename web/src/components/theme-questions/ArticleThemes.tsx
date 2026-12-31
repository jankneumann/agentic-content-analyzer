import { ChevronDown, ChevronUp, X } from "lucide-react"

import { NativeSelect } from "@/components/theme-list/NativeSelect"
import { AnswerButtons } from "@/components/theme-questions/AnswerButtons"
import { Button } from "@/components/ui/button"
import type { QuestionArticle, ThemeAnswer, ThemeQuestion } from "@/lib/api/theme-questions"
import { moved } from "@/lib/theme-questions"

export type ThemeOptions = { label: string; options: { value: string; label: string }[] }[]

interface ArticleThemesProps {
  article: QuestionArticle
  themes: ThemeOptions
  onAnswer: (question: ThemeQuestion, answer: ThemeAnswer) => void
  onAdd: (theme: string) => void
  onRejectRemaining: () => void
  onOrder: (questions: number[]) => void
}

/** All themes of an article: judge the suggested ones, add missing ones, order those that fit. */
export function ArticleThemes({
  article, themes, onAnswer, onAdd, onRejectRemaining, onOrder,
}: ArticleThemesProps) {
  const others = article.questions.filter((question) => !question.drawn)
  const open = article.questions.filter((q) => q.theme && q.answer === null).length
  const byId = new Map(article.questions.map((question) => [question.id, question]))
  const fitting = article.fitting.flatMap((id) => byId.get(id) ?? [])
  const taken = new Set(fitting.map((question) => question.theme?.slug))
  const missing = themes.map((group) => ({
    ...group,
    options: group.options.filter((option) => !taken.has(option.value)),
  }))

  return (
    <div className="space-y-8">
      {others.length > 0 && (
        <section aria-labelledby="other-themes" className="space-y-3">
          <h3 id="other-themes" className="font-semibold">Other suggested themes</h3>
          <p className="text-sm">
            Optional, in alphabetical order. Many won't fit: the search suggests more than it should,
            so that it misses little. They count in the comparison once you have judged all of them.
          </p>
          <ul className="divide-y border-y">
            {others.map((question) => (
              <li
                key={question.id}
                role="group"
                aria-label={question.theme?.name}
                className="flex flex-col gap-2 py-3 sm:flex-row sm:items-start sm:justify-between sm:gap-4"
              >
                <div className="min-w-0">
                  <p className="font-medium break-words">{question.theme?.name}</p>
                  {question.theme?.definition && (
                    <p className="text-muted-foreground text-sm">{question.theme.definition}</p>
                  )}
                </div>
                <AnswerButtons question={question} onAnswer={onAnswer} size="sm" />
              </li>
            ))}
          </ul>
          {open > 0 && (
            <Button variant="outline" onClick={onRejectRemaining}>
              {open === 1 ? "No to the remaining theme" : `No to the remaining ${open} themes`}
            </Button>
          )}
        </section>
      )}

      <section aria-labelledby="fitting-themes" className="space-y-3">
        <h3 id="fitting-themes" className="font-semibold">Themes that fit, most important first</h3>
        {fitting.length === 0 && <p className="text-sm">None yet.</p>}
        <ol className="space-y-2">
          {fitting.map((question, i) => {
            const name = question.theme?.name
            return (
              <li key={question.id} className="flex items-center gap-1 rounded-md border py-1 pr-1 pl-3">
                <span className="min-w-0 flex-1 break-words">{i + 1}. {name}</span>
                <Button
                  variant="ghost" size="icon" aria-label={`Move ${name} up`}
                  disabled={i === 0} onClick={() => onOrder(moved(article.fitting, i, -1))}
                >
                  <ChevronUp className="h-4 w-4" />
                </Button>
                <Button
                  variant="ghost" size="icon" aria-label={`Move ${name} down`}
                  disabled={i === fitting.length - 1}
                  onClick={() => onOrder(moved(article.fitting, i, 1))}
                >
                  <ChevronDown className="h-4 w-4" />
                </Button>
                <Button
                  variant="ghost" size="icon" aria-label={`${name} doesn't fit`}
                  onClick={() => onAnswer(question, "no")}
                >
                  <X className="h-4 w-4" />
                </Button>
              </li>
            )
          })}
        </ol>
        <NativeSelect
          id="add-theme"
          label="Add a theme that is missing"
          value=""
          onChange={(theme) => theme && onAdd(theme)}
          empty="Add a theme that is missing"
          groups={missing}
        />
      </section>
    </div>
  )
}
