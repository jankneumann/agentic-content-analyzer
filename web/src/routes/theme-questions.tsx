/**
 * Theme Questions Page
 *
 * The reader decides which themes fit an article. The answers are the measure
 * for choosing the model that does this later, so no model opinion is shown.
 * Two themes per article are needed; judging and ordering all of them is optional.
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
import { SummaryPoints } from "@/components/reading/SummaryPoints"
import { AnswerButtons } from "@/components/theme-questions/AnswerButtons"
import { ArticleThemes, type ThemeOptions } from "@/components/theme-questions/ArticleThemes"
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
import { pointsHeading } from "@/lib/summary-points"
import {
  nextOpenArticle,
  withAnswer,
  withOrder,
  withRemainingRejected,
} from "@/lib/theme-questions"

export const ThemeQuestionsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "theme-questions",
  component: ThemeQuestionsPage,
})

const KEY = ["theme-questions"]
const DAYS = 21
// One after another, so the last click on a question is the one that stays.
const SCOPE = { id: "theme-questions" }

type Answer = (question: ThemeQuestion, answer: ThemeAnswer, theme?: string) => void

interface Change {
  send: () => Promise<unknown>
  /** Shows the change before the server has replied. Without it the questions are read again. */
  show?: (old: ThemeQuestions) => ThemeQuestions
}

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
  const suggestAll = useMutation({
    mutationFn: themeQuestionsApi.suggestAll,
    scope: SCOPE,
    onError: (failure) => toast.error(failure.message),
    onSettled: () => queryClient.invalidateQueries({ queryKey: KEY }),
  })
  // Reading again before all changes are saved would undo the later ones on the page.
  const outdated = useRef(false)
  const { mutate: change } = useMutation({
    mutationKey: KEY,
    mutationFn: ({ send }: Change) => send(),
    scope: SCOPE,
    onMutate: async ({ show }) => {
      if (!show || queryClient.isFetching({ queryKey: KEY })) outdated.current = true
      await queryClient.cancelQueries({ queryKey: KEY })
      if (show) queryClient.setQueryData<ThemeQuestions>(KEY, (old) => old && show(old))
    },
    onError: (failure) => {
      toast.error(`The answer was not saved: ${failure.message}`)
      outdated.current = true
    },
    onSettled: () => {
      if (!outdated.current || queryClient.isMutating({ mutationKey: KEY }) > 1) return
      outdated.current = false
      queryClient.invalidateQueries({ queryKey: KEY })
    },
  })
  const answer: Answer = (question, value, theme) =>
    change({
      send: () => themeQuestionsApi.answer(question.id, value, theme),
      show: (old) => withAnswer(old, question.id, value, theme),
    })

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
              {article.points.length > 0 && (
                <section className="space-y-2">
                  <h3 className="font-semibold">{pointsHeading(article.structure)}</h3>
                  <SummaryPoints points={article.points} showThemes={false} />
                </section>
              )}
              {article.points.length > 0 && article.insights.length > 0 && (
                <h3 className="font-semibold">What follows</h3>
              )}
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
              fit; a passing mention is not enough. The questions are drawn at random, and unlikely
              themes are among them on purpose: your no shows which model attaches too much. What a
              theme covers is defined on the{" "}
              <Link to="/theme-list" className="underline">theme list</Link>.
            </p>
            {/* While new questions are drawn, these can't be answered any more */}
            <fieldset
              disabled={prepare.isPending || suggestAll.isPending}
              className="min-w-0 space-y-8"
            >
              <div className="divide-y border-y">
                {article.questions.filter((question) => question.drawn).map((question) => (
                  <Question key={question.id} question={question} themes={themes} onAnswer={answer} />
                ))}
              </div>
              {!data.all_suggested && (
                <div className="space-y-2">
                  <p className="text-sm">
                    These are only a sample. You can also judge all themes the search suggests for
                    each article. Your answers stay.
                  </p>
                  <Button variant="outline" onClick={() => suggestAll.mutate()}>
                    {suggestAll.isPending ? "Looking for themes…" : "Show all suggested themes"}
                  </Button>
                </div>
              )}
              <ArticleThemes
                article={article}
                themes={themes}
                onAnswer={answer}
                onAdd={(theme) =>
                  change({ send: () => themeQuestionsApi.addTheme(article.content_id, theme) })
                }
                onRejectRemaining={() =>
                  change({
                    send: () => themeQuestionsApi.rejectRemaining(article.content_id),
                    show: (old) => withRemainingRejected(old, article.content_id),
                  })
                }
                onOrder={(questions) =>
                  change({
                    send: () => themeQuestionsApi.order(article.content_id, questions),
                    show: (old) => withOrder(old, article.content_id, questions),
                  })
                }
              />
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

const hasApproved = (themes: ThemeOptions) => themes.some((group) => group.options.length > 0)

interface QuestionProps {
  question: ThemeQuestion
  themes: ThemeOptions
  onAnswer: Answer
}

function Question({ question, themes, onAnswer }: QuestionProps) {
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
      <AnswerButtons question={question} onAnswer={onAnswer} />
    </div>
  )
}
