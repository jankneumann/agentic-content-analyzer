/**
 * Link Questions Page
 *
 * The reader says how pairs of articles are linked. The answers show whether a
 * model can find such links, so no model opinion is shown.
 *
 * Route: /link-questions
 */

import { useRef, useState } from "react"
import { createRoute, Link } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { ChevronLeft, ChevronRight } from "lucide-react"
import { toast } from "sonner"

import { Route as rootRoute } from "./__root"
import { PageContainer } from "@/components/layout"
import { SummaryPoints } from "@/components/reading/SummaryPoints"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Label } from "@/components/ui/label"
import { Progress } from "@/components/ui/progress"
import { Skeleton } from "@/components/ui/skeleton"
import {
  linkQuestionsApi,
  type LinkedArticle,
  type LinkKind,
  type LinkPair,
  type LinkPairs,
} from "@/lib/api/link-questions"
import { formatUtcDay } from "@/lib/dates"
import { pointsHeading } from "@/lib/summary-points"

export const LinkQuestionsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "link-questions",
  component: LinkQuestionsPage,
})

const KEY = ["link-questions"]
const DAYS = 30

const KINDS: { kind: LinkKind; label: string; help: string }[] = [
  {
    kind: "same_news",
    label: "Same news",
    help: "Both report the same event, release or announcement.",
  },
  {
    kind: "builds_on",
    label: "The newer builds on the older",
    help: "It continues its story, answers it, or relies on what it says.",
  },
  {
    kind: "contradicts",
    label: "They contradict each other",
    help: "Their main statements can't both be right.",
  },
]

function LinkQuestionsPage() {
  const queryClient = useQueryClient()
  const { data, error, isLoading, refetch } = useQuery({
    queryKey: KEY,
    queryFn: linkQuestionsApi.read,
  })
  // Until the reader moves, the first open pair.
  const [chosen, setChosen] = useState<number>()
  const [start, setStart] = useState<number>()
  const top = useRef<HTMLDivElement>(null)
  if (data && start === undefined) setStart(Math.max(nextOpen(data), 0))
  const position = Math.min(chosen ?? start ?? 0, Math.max((data?.pairs.length ?? 0) - 1, 0))
  const pair = data?.pairs[position]

  const go = (to: number) => {
    setChosen(to)
    top.current?.scrollIntoView()
  }
  const prepare = useMutation({
    mutationFn: () => linkQuestionsApi.prepare(DAYS),
    onSuccess: () => go(0),
    onError: (failure) => toast.error(failure.message),
    onSettled: () => queryClient.invalidateQueries({ queryKey: KEY }),
  })
  const answer = useMutation({
    mutationFn: ({ id, links }: { id: number; links: LinkKind[] | null }) =>
      linkQuestionsApi.answer(id, links),
    onSuccess: (_, { id, links }) => {
      if (!data) return
      const saved = withLinks(data, id, links)
      queryClient.setQueryData(KEY, saved)
      const next = nextOpen(saved, position)
      if (next >= 0) go(next)
    },
    onError: (failure) => toast.error(`The answer was not saved: ${failure.message}`),
  })

  return (
    <PageContainer
      title="Link Questions"
      description="Your answers show whether a model can find links between articles"
    >
      <div ref={top} className="mx-auto max-w-5xl scroll-mt-20 space-y-6">
        {isLoading && <Skeleton className="h-64 w-full" />}
        {error && (
          <div className="space-y-3">
            <p>The pairs could not be loaded: {error.message}</p>
            <Button variant="outline" onClick={() => refetch()}>Try again</Button>
          </div>
        )}

        {data && !pair && (
          <div className="space-y-4">
            <p>
              You get up to 60 pairs of articles and say how they are linked. Several models then
              answer the same questions, and a report shows how close each one comes. You can stop
              at any time and continue later.
            </p>
            <Button disabled={prepare.isPending} onClick={() => prepare.mutate()}>
              {prepare.isPending ? "Preparing pairs…" : `Prepare pairs from the last ${DAYS} days`}
            </Button>
          </div>
        )}

        {data && pair && (
          <>
            <div className="space-y-2">
              <p className="text-sm">
                {data.answered === data.total
                  ? `All ${data.total} pairs answered. Thank you! You can still change answers.`
                  : `${data.answered} of ${data.total} pairs answered`}
              </p>
              <Progress value={(100 * data.answered) / data.total} aria-label="Pairs answered" />
            </div>

            <div className="grid gap-4 md:grid-cols-2">
              <Article heading="Older article" article={pair.older} />
              <Article heading="Newer article" article={pair.newer} />
            </div>

            <Answer
              key={pair.id}
              pair={pair}
              saving={answer.isPending}
              onAnswer={(links) => answer.mutate({ id: pair.id, links })}
            />

            <div className="flex items-center justify-between gap-2">
              <Button
                variant="outline" size="icon" aria-label="Previous pair"
                disabled={position === 0} onClick={() => go(position - 1)}
              >
                <ChevronLeft className="h-4 w-4" />
              </Button>
              <span className="text-muted-foreground text-sm">
                Pair {position + 1} of {data.pairs.length}
              </span>
              <Button
                variant="outline" size="icon" aria-label="Next pair"
                disabled={position === data.pairs.length - 1} onClick={() => go(position + 1)}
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

function Article({ heading, article }: { heading: string; article: LinkedArticle }) {
  return (
    <article aria-label={heading} className="bg-card min-w-0 space-y-3 rounded-lg border p-4">
      <p className="text-muted-foreground text-sm">
        {[heading, formatUtcDay(article.published_on, "MMM d"), article.publication]
          .filter(Boolean)
          .join(" · ")}
      </p>
      <h2 className="text-lg font-semibold break-words">{article.title}</h2>
      <p className="text-sm leading-relaxed whitespace-pre-wrap">{article.executive_summary}</p>
      {article.points.length > 0 && (
        <details className="text-sm">
          <summary className="cursor-pointer font-medium">
            {pointsHeading(article.structure)} ({article.points.length})
          </summary>
          <div className="pt-3">
            <SummaryPoints points={article.points} showThemes={false} />
          </div>
        </details>
      )}
      <Link
        to="/contents/$id"
        params={{ id: String(article.content_id) }}
        target="_blank"
        className="inline-block text-sm underline"
      >
        Read the whole article
      </Link>
    </article>
  )
}

interface AnswerProps {
  pair: LinkPair
  saving: boolean
  onAnswer: (links: LinkKind[] | null) => void
}

function Answer({ pair, saving, onAnswer }: AnswerProps) {
  const [links, setLinks] = useState<LinkKind[]>(pair.links ?? [])
  return (
    <fieldset disabled={saving} className="space-y-4 border-y py-5">
      <legend className="float-left w-full pb-3 font-medium">How are they linked?</legend>
      <ul className="clear-both space-y-3">
        {KINDS.map(({ kind, label, help }) => (
          <li key={kind} className="flex gap-3">
            <Checkbox
              id={kind}
              className="mt-0.5"
              checked={links.includes(kind)}
              onCheckedChange={(checked) =>
                setLinks(checked === true ? [...links, kind] : links.filter((k) => k !== kind))
              }
              aria-describedby={`${kind}-help`}
            />
            <div className="space-y-1">
              <Label htmlFor={kind}>{label}</Label>
              <p id={`${kind}-help`} className="text-muted-foreground text-sm">{help}</p>
            </div>
          </li>
        ))}
      </ul>
      <p className="text-sm">
        Being about the same subject is not a link. Many pairs have none, and that is a useful
        answer too.
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <Button onClick={() => onAnswer(links)}>{links.length > 0 ? "Save" : "No link"}</Button>
        <Button variant="outline" onClick={() => onAnswer(null)}>Not sure</Button>
        {pair.answered && <p className="text-muted-foreground text-sm">Your answer: {said(pair)}</p>}
      </div>
    </fieldset>
  )
}

function said({ links }: LinkPair): string {
  if (links === null) return "Not sure"
  const chosen = KINDS.filter(({ kind }) => links.includes(kind)).map(({ label }) => label)
  return chosen.join(", ") || "No link"
}

function withLinks(data: LinkPairs, id: number, links: LinkKind[] | null): LinkPairs {
  const pairs = data.pairs.map((pair) => (pair.id === id ? { ...pair, links, answered: true } : pair))
  return { ...data, pairs, answered: pairs.filter((pair) => pair.answered).length }
}

/** Position of the next open pair after this one, from the start if need be; -1 if none. */
function nextOpen({ pairs }: LinkPairs, after = -1): number {
  const later = pairs.findIndex((pair, index) => index > after && !pair.answered)
  return later >= 0 ? later : pairs.findIndex((pair) => !pair.answered)
}
