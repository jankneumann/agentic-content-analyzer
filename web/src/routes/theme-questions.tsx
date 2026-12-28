/**
 * Theme Questions Page
 *
 * The reader decides which themes fit an article. The answers are the measure
 * for choosing the model that does this later, so no model opinion is shown.
 *
 * Route: /theme-questions
 */

import { useRef, useState } from "react"
import { createRoute, Link } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { ChevronLeft, ChevronRight } from "lucide-react"
import { toast } from "sonner"

import { Route as rootRoute } from "./__root"
import { PageContainer } from "@/components/layout"
import { NativeSelect } from "@/components/theme-list/NativeSelect"
import { Button } from "@/components/ui/button"
import { Progress } from "@/components/ui/progress"
import { Skeleton } from "@/components/ui/skeleton"
import { themeListApi } from "@/lib/api/theme-list"
import {
  themeQuestionsApi,
  type ThemeAnswer,
  type ThemeQuestion,
  type ThemeQuestions,
} from "@/lib/api/theme-questions"
import { nextOpenArticle, withAnswer } from "@/lib/theme-questions"

export const ThemeQuestionsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "theme-questions",
  component: ThemeQuestionsPage,
})

const KEY = ["theme-questions"]
const DAYS = 21

type Answer = (question: ThemeQuestion, answer: ThemeAnswer, theme?: string) => void

function ThemeQuestionsPage() {
  const queryClient = useQueryClient()
  const { data, error, isLoading, refetch } = useQuery({
    queryKey: KEY,
    queryFn: themeQuestionsApi.read,
  })
  const { data: list } = useQuery({ queryKey: ["theme-list"], queryFn: themeListApi.read })
  // Until the reader moves, the first article with an open question.
  const [chosen, setChosen] = useState<number>()
  const [start, setStart] = useState<number>()
  const top = useRef<HTMLDivElement>(null)
  if (data && start === undefined) setStart(nextOpenArticle(data) ?? 0)
  const position = Math.min(chosen ?? start ?? 0, Math.max((data?.articles.length ?? 0) - 1, 0))
  const article = data?.articles[position]

  const prepare = useMutation({
    mutationFn: () => themeQuestionsApi.prepare(DAYS),
    onSuccess: () => go(0),
    onError: (failure) => toast.error(failure.message),
    onSettled: () => queryClient.invalidateQueries({ queryKey: KEY }),
  })
  const save = useMutation({
    mutationFn: (v: { id: number; answer: ThemeAnswer; theme?: string }) =>
      themeQuestionsApi.answer(v.id, v.answer, v.theme),
    // One after another, so the last click on a question is the one that stays.
    scope: { id: "theme-questions" },
    onMutate: async (v) => {
      await queryClient.cancelQueries({ queryKey: KEY })
      queryClient.setQueryData<ThemeQuestions>(
        KEY,
        (old) => old && withAnswer(old, v.id, v.answer, v.theme)
      )
    },
    onError: (failure) => {
      toast.error(`The answer was not saved: ${failure.message}`)
      queryClient.invalidateQueries({ queryKey: KEY })
    },
  })
  const answer: Answer = (question, value, theme) =>
    save.mutate({ id: question.id, answer: value, theme })

  const go = (to: number) => {
    setChosen(to)
    top.current?.scrollIntoView()
  }
  const themes = list
    ? [...list.areas.flatMap((area) => area.groups), { name: "Not grouped yet", themes: list.ungrouped }].map(
        (group) => ({
          label: group.name,
          options: group.themes
            .filter((theme) => theme.status !== "proposed")
            .map((theme) => ({ value: theme.slug, label: theme.name })),
        })
      )
    : []
  const nextOpen = data && nextOpenArticle(data, position)

  return (
    <PageContainer
      title="Theme Questions"
      description="Your answers decide which model files articles under themes"
    >
      <div ref={top} className="mx-auto max-w-3xl scroll-mt-20 space-y-6">
        {isLoading && <Skeleton className="h-64 w-full" />}
        {error && (
          <div className="space-y-3">
            <p>The questions could not be loaded: {error.message}</p>
            <Button variant="outline" onClick={() => refetch()}>Try again</Button>
          </div>
        )}

        {data && !article && (
          <div className="space-y-4">
            <p>
              You get about 100 questions on whether a theme fits an article, and 40 on which theme
              a name means. Several models then answer the same questions, and the one closest to
              you is used. You can stop at any time and continue later.
            </p>
            <p>
              The questions are about single articles only, so check the{" "}
              <Link to="/article-types" className="underline">article types</Link> first.
            </p>
            {list && !hasApproved(themes) ? (
              <p>
                First approve the <Link to="/theme-list" className="underline">theme list</Link>. The
                questions are about its themes.
              </p>
            ) : (
              <Button disabled={prepare.isPending || !list} onClick={() => prepare.mutate()}>
                {prepare.isPending ? "Preparing questions…" : `Prepare questions from the last ${DAYS} days`}
              </Button>
            )}
          </div>
        )}

        {data && article && (
          <>
            <div className="space-y-2">
              <p className="text-sm">
                {data.answered === data.total
                  ? `All ${data.total} questions answered. Thank you! You can still change answers.`
                  : `${data.answered} of ${data.total} questions answered`}
              </p>
              <Progress
                value={(100 * data.answered) / data.total}
                aria-label="Questions answered"
              />
              {data.answered === 0 && (
                <div className="flex flex-wrap items-center gap-x-4 gap-y-2 pt-1 text-sm">
                  <span>
                    Changed the <Link to="/article-types" className="underline">article types</Link>?
                    Until your first answer you can draw new questions.
                  </span>
                  <Button
                    variant="outline" size="sm"
                    disabled={prepare.isPending} onClick={() => prepare.mutate()}
                  >
                    {prepare.isPending ? "Preparing questions…" : "Draw again"}
                  </Button>
                </div>
              )}
            </div>

            <article className="space-y-3">
              <p className="text-muted-foreground text-sm">
                Article {position + 1} of {data.articles.length}
                {article.publication && ` · ${article.publication}`}
              </p>
              <h2 className="text-xl font-semibold break-words">{article.title}</h2>
              <p className="leading-relaxed whitespace-pre-wrap">{article.executive_summary}</p>
              {article.insights.length > 0 && (
                <ul className="list-disc space-y-1 pl-5">
                  {article.insights.map((insight, i) => (
                    <li key={i}>{insight}</li>
                  ))}
                </ul>
              )}
              <Link
                to="/contents/$id"
                params={{ id: String(article.content_id) }}
                target="_blank"
                className="text-sm underline"
              >
                Read the whole article
              </Link>
            </article>

            <p className="text-sm">
              Say yes when a substantial part of the article is about the theme. Several themes can
              fit; a passing mention is not enough.
            </p>
            {/* While new questions are drawn, these can't be answered any more */}
            <fieldset disabled={prepare.isPending} className="min-w-0 divide-y border-y">
              {article.questions.map((question) => (
                <Question key={question.id} question={question} themes={themes} onAnswer={answer} />
              ))}
            </fieldset>

            <div className="flex items-center justify-between gap-2">
              <Button
                variant="outline" size="icon" aria-label="Previous article"
                disabled={position === 0} onClick={() => go(position - 1)}
              >
                <ChevronLeft className="h-4 w-4" />
              </Button>
              {nextOpen !== undefined && nextOpen !== position && (
                <Button onClick={() => go(nextOpen)}>Next open question</Button>
              )}
              <Button
                variant="outline" size="icon" aria-label="Next article"
                disabled={position === data.articles.length - 1} onClick={() => go(position + 1)}
              >
                <ChevronRight className="h-4 w-4" />
              </Button>
            </div>
          </>
        )}
      </div>
    </PageContainer>
  )
}

type ThemeOptions = { label: string; options: { value: string; label: string }[] }[]

const hasApproved = (themes: ThemeOptions) => themes.some((group) => group.options.length > 0)

interface QuestionProps {
  question: ThemeQuestion
  themes: ThemeOptions
  onAnswer: Answer
}

function Question({ question, themes, onAnswer }: QuestionProps) {
  const choices: [ThemeAnswer, string][] = question.theme
    ? [["yes", "Yes"], ["no", "No"], ["unsure", "Not sure"]]
    : [["none", "No theme fits"], ["unsure", "Not sure"]]
  const title = question.theme
    ? `Is a substantial part about “${question.theme.name}”?`
    : `Which theme does “${question.name}” mean?`

  return (
    <div role="group" aria-label={title} className="space-y-3 py-5">
      <h3 className="font-medium break-words">{title}</h3>
      {question.theme?.definition && <p className="text-sm">{question.theme.definition}</p>}
      {!question.theme && (
        <NativeSelect
          id={`theme-for-${question.id}`}
          label={title}
          value={question.answer_theme ?? ""}
          onChange={(theme) => theme && onAnswer(question, "theme", theme)}
          empty="Choose a theme"
          groups={themes}
        />
      )}
      <div className="flex flex-wrap gap-2">
        {choices.map(([value, label]) => (
          <Button
            key={value}
            variant={question.answer === value ? "default" : "outline"}
            aria-pressed={question.answer === value}
            onClick={() => onAnswer(question, value)}
          >
            {label}
          </Button>
        ))}
      </div>
    </div>
  )
}
