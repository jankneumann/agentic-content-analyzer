/**
 * Article Types Page
 *
 * A model decides whether an article has one subject or collects separate items.
 * The reader checks a sample and can set a type for all issues of a publication.
 *
 * Route: /article-types
 */

import { useRef, useState } from "react"
import { flushSync } from "react-dom"
import { createRoute } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { ChevronDown, ChevronUp } from "lucide-react"
import { toast } from "sonner"

import { Route as rootRoute } from "./__root"
import { PageContainer } from "@/components/layout"
import { ContentReader } from "@/components/reading/ContentReader"
import { NativeSelect } from "@/components/theme-list/NativeSelect"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import {
  articleTypesApi,
  type ArticleType,
  type ArticleTypes,
  type TypedArticle,
} from "@/lib/api/article-types"
import { useContent } from "@/hooks/use-contents"
import {
  describeErrors,
  describePublication,
  describeTypes,
  recognizeAll,
  TYPE_LABELS,
} from "@/lib/article-types"

export const ArticleTypesRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "article-types",
  component: ArticleTypesPage,
})

const DAYS = 21
const KEY = ["article-types", DAYS]
const TYPES = Object.entries(TYPE_LABELS) as [ArticleType, string][]
const ALWAYS = [
  { label: "Always", options: TYPES.map(([value, label]) => ({ value, label: `Always: ${label}` })) },
]

function ArticleTypesPage() {
  const queryClient = useQueryClient()
  const { data, error, isLoading, refetch } = useQuery({
    queryKey: KEY,
    queryFn: () => articleTypesApi.read(DAYS),
  })
  const [left, setLeft] = useState<number>()
  const reload = () => queryClient.invalidateQueries({ queryKey: KEY })

  const recognize = useMutation({
    mutationFn: (again: boolean) =>
      recognizeAll((restart) => articleTypesApi.recognize(DAYS, restart), setLeft, again),
    onSuccess: (result) => {
      if (result.open) toast.error(`${result.open} articles could not be recognized: ${result.error}`)
    },
    onError: (failure) => toast.error(failure.message),
    onSettled: () => {
      setLeft(undefined)
      return reload()
    },
  })
  const setType = useMutation({
    mutationFn: (v: { id: number; type: ArticleType }) => articleTypesApi.setType(v.id, v.type),
    // One after another, so the last click on an article is the one that stays.
    scope: { id: "article-types" },
    onMutate: async (v) => {
      await queryClient.cancelQueries({ queryKey: KEY })
      queryClient.setQueryData<ArticleTypes>(
        KEY,
        (old) =>
          old && {
            ...old,
            to_check: old.to_check.map((article) =>
              article.content_id === v.id ? { ...article, reader_type: v.type } : article
            ),
          }
      )
    },
    onError: (failure) => toast.error(`The type was not saved: ${failure.message}`),
    onSettled: reload,
  })
  const setPublication = useMutation({
    mutationFn: (v: { publication: string; type: ArticleType | null }) =>
      articleTypesApi.setPublication(v.publication, v.type),
    onError: (failure) => toast.error(`The publication was not changed: ${failure.message}`),
    onSettled: reload,
  })

  const found = data && describeTypes(data.model_types)
  const checkedHere = data?.to_check.filter((article) => article.reader_type).length ?? 0

  return (
    <PageContainer
      title="Article Types"
      description="One article, or a collection of news from elsewhere"
      // Otherwise the answers of an open article could not stay in view
      className="overflow-visible"
    >
      <div className="mx-auto max-w-3xl space-y-8">
        {isLoading && <Skeleton className="h-64 w-full" />}
        {error && (
          <div className="space-y-3">
            <p>The article types could not be loaded: {error.message}</p>
            <Button variant="outline" onClick={() => refetch()}>Try again</Button>
          </div>
        )}

        {data && (
          <section className="space-y-3">
            <p>
              A single article gets its own themes. A news collection has no theme of its own; later
              its items will be filed one by one. Videos, podcasts, papers and posts always count as
              single articles.
            </p>
            {data.articles === 0 && <p>There are no summaries from the last {DAYS} days.</p>}
            {found && (
              <p>
                In the last {DAYS} days the model found {found}.
              </p>
            )}
            {recognize.isPending ? (
              <Button disabled>
                {left === undefined ? "Recognizing…" : `Recognizing… ${left} left`}
              </Button>
            ) : data.open > 0 ? (
              <>
                <p>
                  {data.open} of {data.articles} articles from the last {DAYS} days have no type yet.
                </p>
                <Button onClick={() => recognize.mutate(false)}>Recognize article types</Button>
              </>
            ) : (
              found && (
                <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
                  <Button variant="outline" onClick={() => recognize.mutate(true)}>
                    Recognize again
                  </Button>
                  <span className="text-sm">Useful after changing the model. Your answers stay.</span>
                </div>
              )
            )}
          </section>
        )}

        {data && data.to_check.length > 0 && !recognize.isPending && (
          <section className="space-y-3">
            <h2 className="text-xl font-semibold">Check the types</h2>
            <p aria-live="polite">
              {checkedHere} of {data.to_check.length} checked. {describeErrors(data)}
            </p>
            <p>
              Choose what each one is; the suggestion is the model's. Most were picked because the
              model was unsure, so expect mistakes. The others show whether it is right when it is
              sure.
            </p>
            <ul className="divide-y border-y">
              {data.to_check.map((article) => (
                <CheckedArticle
                  key={article.content_id}
                  article={article}
                  onChoose={(type) => setType.mutate({ id: article.content_id, type })}
                />
              ))}
            </ul>
          </section>
        )}

        {data && data.publications.length > 0 && !recognize.isPending && (
          <section className="space-y-3">
            <h2 className="text-xl font-semibold">Publications</h2>
            <p>
              If the model keeps getting a publication wrong, set a type for all its issues. An
              article you checked yourself keeps your answer.
            </p>
            <ul className="divide-y border-y">
              {data.publications.map((row) => (
                <li
                  key={row.publication}
                  className="grid gap-2 py-3 sm:grid-cols-[minmax(0,1fr)_15rem] sm:items-center"
                >
                  <div className="min-w-0">
                    <p className="font-medium break-words">{row.publication}</p>
                    <p className="text-muted-foreground text-sm">{describePublication(row)}</p>
                  </div>
                  <NativeSelect
                    id={`type-of-${row.publication}`}
                    label={`Type of ${row.publication}`}
                    value={row.always ?? ""}
                    onChange={(type) =>
                      setPublication.mutate({
                        publication: row.publication,
                        type: (type || null) as ArticleType | null,
                      })
                    }
                    empty="Decide each issue"
                    groups={ALWAYS}
                  />
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>
    </PageContainer>
  )
}

interface CheckedArticleProps {
  article: TypedArticle
  onChoose: (type: ArticleType) => void
}

function CheckedArticle({ article, onChoose }: CheckedArticleProps) {
  const [open, setOpen] = useState(false)
  const item = useRef<HTMLLIElement>(null)
  const close = () => {
    // Closing a long article would otherwise leave the reader far down the list.
    // It has to be gone first, or its place is still where the reader is.
    flushSync(() => setOpen(false))
    item.current?.scrollIntoView({ block: "nearest" })
  }

  return (
    <li ref={item} className="py-4">
      {/* Stays in view while the article below is read */}
      <div className={open ? "bg-background sticky top-0 z-10 space-y-2 border-b py-3" : "space-y-2"}>
        {article.publication && (
          <p className="text-muted-foreground text-sm">{article.publication}</p>
        )}
        <h3 className="font-medium break-words">{article.title}</h3>
        {!open && <p className="line-clamp-3 text-sm">{article.executive_summary}</p>}
        <div role="group" aria-label={`Type of ${article.title}`} className="flex flex-wrap gap-2">
          {TYPES.map(([type, label]) => (
            <Button
              key={type}
              size="sm"
              variant={article.reader_type === type ? "default" : "outline"}
              aria-pressed={article.reader_type === type}
              onClick={() => onChoose(type)}
            >
              {label}
              {article.model_type === type && " (suggested)"}
            </Button>
          ))}
        </div>
        <Button
          variant="ghost" size="sm" className="-ml-2"
          aria-expanded={open} onClick={() => (open ? close() : setOpen(true))}
        >
          {open ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
          {open ? "Hide article" : "Show full article"}
        </Button>
      </div>
      {open && <FullArticle id={article.content_id} />}
    </li>
  )
}

function FullArticle({ id }: { id: number }) {
  const { data, error, refetch } = useContent(id)
  if (error) {
    return (
      <div className="space-y-3 py-4">
        <p>The article could not be loaded: {error.message}</p>
        <Button variant="outline" onClick={() => refetch()}>Try again</Button>
      </div>
    )
  }
  return data ? <ContentReader content={data} /> : <Skeleton className="my-4 h-64 w-full" />
}
