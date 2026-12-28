/**
 * Article Types Page
 *
 * A model decides whether an article has one subject or collects separate items.
 * The reader checks a sample and can set a type for all issues of a publication.
 *
 * Route: /article-types
 */

import { useState } from "react"
import { createRoute, Link } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { Route as rootRoute } from "./__root"
import { PageContainer } from "@/components/layout"
import { NativeSelect } from "@/components/theme-list/NativeSelect"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import {
  articleTypesApi,
  type ArticleType,
  type ArticleTypes,
  type TypedArticle,
} from "@/lib/api/article-types"
import { describePublication, recognizeAll, TYPE_LABELS } from "@/lib/article-types"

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
    mutationFn: () => recognizeAll(() => articleTypesApi.recognize(DAYS), setLeft),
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

  const checkedHere = data?.to_check.filter((article) => article.reader_type).length ?? 0

  return (
    <PageContainer
      title="Article Types"
      description="One article, or a collection of news from elsewhere"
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
            {data.open > 0 && (
              <>
                <p>
                  {data.open} of {data.articles} articles from the last {DAYS} days have no type yet.
                </p>
                <Button disabled={recognize.isPending} onClick={() => recognize.mutate()}>
                  {recognize.isPending
                    ? `Recognizing… ${left ?? data.open} left`
                    : "Recognize article types"}
                </Button>
              </>
            )}
          </section>
        )}

        {data && data.to_check.length > 0 && !recognize.isPending && (
          <section className="space-y-3">
            <h2 className="text-xl font-semibold">Check the types</h2>
            <p aria-live="polite">
              {checkedHere} of {data.to_check.length} checked
              {data.checked > 0 && `, the model was wrong on ${data.wrong}`}. Choose what each one is;
              the suggestion is the model's.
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
  return (
    <li className="space-y-2 py-4">
      {article.publication && (
        <p className="text-muted-foreground text-sm">{article.publication}</p>
      )}
      <Link
        to="/contents/$id"
        params={{ id: String(article.content_id) }}
        target="_blank"
        className="font-medium break-words underline"
      >
        {article.title}
      </Link>
      <p className="line-clamp-3 text-sm">{article.executive_summary}</p>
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
    </li>
  )
}
