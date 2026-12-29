/**
 * Publications Page
 *
 * A model compares articles with the theme list. The reader decides which
 * newsletters and feeds to keep, check article by article, or reject.
 *
 * Route: /publications
 */

import { useState } from "react"
import { createRoute, Link } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { ChevronDown, ChevronUp } from "lucide-react"
import { toast } from "sonner"

import { Route as rootRoute } from "./__root"
import { PageContainer } from "@/components/layout"
import { NativeSelect } from "@/components/theme-list/NativeSelect"
import { MailLabels } from "@/components/publications/MailLabels"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { useNewTabProps } from "@/hooks/use-pointer-hover"
import {
  publicationsApi,
  type Publication,
  type PublicationRule,
  type Publications,
  type RejectReason,
} from "@/lib/api/publications"
import { recognizeAll } from "@/lib/article-types"
import {
  describeExample,
  describeFit,
  groupPublications,
  REASON_LABELS,
  RULE_LABELS,
} from "@/lib/publications"

export const PublicationsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "publications",
  component: PublicationsPage,
})

const DAYS = 21
const KEY = ["publications", DAYS]
const RULES = Object.entries(RULE_LABELS) as [PublicationRule, string][]
const REASONS = [
  {
    label: "Reason",
    options: Object.entries(REASON_LABELS).map(([value, label]) => ({ value, label })),
  },
]

interface Decision {
  publication: string
  rule: PublicationRule | null
  reason: RejectReason | null
}

function PublicationsPage() {
  const queryClient = useQueryClient()
  const { data, error, isLoading, refetch } = useQuery({
    queryKey: KEY,
    queryFn: () => publicationsApi.read(DAYS),
  })
  const [left, setLeft] = useState<number>()

  const check = useMutation({
    mutationFn: (again: boolean) =>
      recognizeAll((restart) => publicationsApi.check(DAYS, restart), setLeft, again),
    onSuccess: (result) => {
      if (result.open) toast.error(`${result.open} articles could not be checked: ${result.error}`)
    },
    onError: (failure) => toast.error(failure.message),
    onSettled: () => {
      setLeft(undefined)
      return queryClient.invalidateQueries({ queryKey: KEY })
    },
  })
  const decide = useMutation({
    mutationFn: (v: Decision) => publicationsApi.setRule(v.publication, v.rule, v.reason),
    // One after another, so the last click on a publication is the one that stays.
    scope: { id: "publications" },
    onMutate: async (v) => {
      await queryClient.cancelQueries({ queryKey: KEY })
      queryClient.setQueryData<Publications>(
        KEY,
        (old) =>
          old && {
            ...old,
            publications: old.publications.map((row) =>
              row.publication === v.publication ? { ...row, rule: v.rule, reason: v.reason } : row
            ),
          }
      )
    },
    onError: (failure) => toast.error(`The decision was not saved: ${failure.message}`),
    // Summaries, article types and theme questions depend on it too
    onSettled: () => queryClient.invalidateQueries(),
  })

  const sections = data && groupPublications(data.publications)
  const list = (rows: Publication[]) => (
    <ul className="divide-y border-y">
      {rows.map((row) => (
        <PublicationRow
          key={row.publication}
          row={row}
          onDecide={(rule, reason) => decide.mutate({ publication: row.publication, rule, reason })}
        />
      ))}
    </ul>
  )

  return (
    <PageContainer title="Publications" description="Which newsletters and feeds to keep or reject">
      <div className="mx-auto max-w-3xl space-y-8">
        {isLoading && <Skeleton className="h-64 w-full" />}
        {error && (
          <div className="space-y-3">
            <p>The publications could not be loaded: {error.message}</p>
            <Button variant="outline" onClick={() => refetch()}>Try again</Button>
          </div>
        )}

        {data && (
          <section className="space-y-3">
            <p>
              A model compares each newsletter and feed article with your{" "}
              <Link to="/theme-list" className="underline">theme list</Link>. Nothing is rejected for
              its subject until you decide. Articles in other languages are left out unless you keep
              the publication.
            </p>
            {!data.has_themes ? (
              <p>Approve your theme list first, so there is something to compare with.</p>
            ) : check.isPending ? (
              <Button disabled>{left === undefined ? "Checking…" : `Checking… ${left} left`}</Button>
            ) : data.open > 0 ? (
              <>
                <p>{data.open} articles from the last {DAYS} days are not checked yet.</p>
                <Button onClick={() => check.mutate(false)}>Check articles</Button>
              </>
            ) : data.publications.length === 0 ? (
              <p>There are no newsletters or feed articles from the last {DAYS} days.</p>
            ) : (
              <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
                <Button variant="outline" onClick={() => check.mutate(true)}>Check again</Button>
                <span className="text-sm">
                  Useful after changing the theme list. Your decisions stay.
                </span>
              </div>
            )}
          </section>
        )}

        {sections && !check.isPending && (
          <>
            {sections.toDecide.length > 0 && (
              <section className="space-y-3">
                <h2 className="text-xl font-semibold">To decide ({sections.toDecide.length})</h2>
                <p>Many of their articles don't fit your themes.</p>
                {list(sections.toDecide)}
              </section>
            )}
            <MailLabels />
            <Folded title="Not in English" rows={sections.notEnglish}>
              <p>These are left out already. Keep one to get its articles anyway.</p>
              {list(sections.notEnglish)}
            </Folded>
            <Folded title="Fit your themes, or not checked" rows={sections.fitting}>
              <p>These stay without a decision.</p>
              {list(sections.fitting)}
            </Folded>
            <Folded title="Decided" rows={sections.decided}>
              <p>Press the chosen answer again to take it back.</p>
              {list(sections.decided)}
            </Folded>
          </>
        )}
      </div>
    </PageContainer>
  )
}

interface FoldedProps {
  title: string
  rows: Publication[]
  children: React.ReactNode
}

function Folded({ title, rows, children }: FoldedProps) {
  if (rows.length === 0) return null
  return (
    <details className="space-y-3">
      <summary className="cursor-pointer text-xl font-semibold">
        {title} ({rows.length})
      </summary>
      {children}
    </details>
  )
}

interface PublicationRowProps {
  row: Publication
  onDecide: (rule: PublicationRule | null, reason: RejectReason | null) => void
}

function PublicationRow({ row, onDecide }: PublicationRowProps) {
  const [open, setOpen] = useState(false)
  const newTabProps = useNewTabProps()

  return (
    <li className="space-y-2 py-4">
      <h3 className="font-medium break-words">{row.publication}</h3>
      <p className="text-muted-foreground text-sm">
        {describeFit(row)}
        {row.labels.length > 0 && ` · Mail label: ${row.labels.join(", ")}`}
      </p>
      <div role="group" aria-label={`Decision on ${row.publication}`} className="flex flex-wrap gap-2">
        {RULES.map(([rule, label]) => (
          <Button
            key={rule}
            size="sm"
            variant={row.rule === rule ? "default" : "outline"}
            aria-pressed={row.rule === rule}
            onClick={() =>
              row.rule === rule
                ? onDecide(null, null)
                : onDecide(rule, rule === "reject" ? "unrelated" : null)
            }
          >
            {label}
            {row.suggestion === rule && " (suggested)"}
          </Button>
        ))}
      </div>
      {row.rule === "reject" && (
        <div className="sm:w-60">
          <NativeSelect
            id={`reason-${row.publication}`}
            label={`Reason for rejecting ${row.publication}`}
            value={row.reason ?? "unrelated"}
            onChange={(reason) => onDecide("reject", reason as RejectReason)}
            groups={REASONS}
          />
        </div>
      )}
      {row.examples.length > 0 && (
        <Button
          variant="ghost" size="sm" className="-ml-2"
          aria-expanded={open} onClick={() => setOpen(!open)}
        >
          {open ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
          {open ? "Hide articles" : "Show articles"}
        </Button>
      )}
      {open && (
        <ul className="space-y-2 text-sm">
          {row.examples.map((article) => (
            <li key={article.content_id}>
              <Link
                to="/contents/$id"
                params={{ id: String(article.content_id) }}
                className="break-words underline"
                {...newTabProps}
              >
                {article.title}
              </Link>
              <p className="text-muted-foreground">{describeExample(article)}</p>
            </li>
          ))}
        </ul>
      )}
    </li>
  )
}
