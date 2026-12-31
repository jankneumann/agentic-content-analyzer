/**
 * Theme Matches Page
 *
 * The themes of new articles. A model suggests them, the reader decides where it is
 * unsure and can change every match.
 *
 * Route: /theme-matches
 */

import { useRef, useState } from "react"
import { createRoute, Link } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { Route as rootRoute } from "./__root"
import { PageContainer } from "@/components/layout"
import { NativeSelect } from "@/components/theme-list/NativeSelect"
import { ArticleCard } from "@/components/theme-matches/ArticleCard"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { themeListApi } from "@/lib/api/theme-list"
import {
  themeMatchesApi,
  type MatchedArticle,
  type MatchedTheme,
  type ThemeDecision,
  type ThemeMatches,
  type Website,
} from "@/lib/api/theme-matches"
import { themeOptions } from "@/lib/theme-list"
import { fittingThemes, groupMatches, MAX_THEMES, withDecision } from "@/lib/theme-matches"

export const ThemeMatchesRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "theme-matches",
  component: ThemeMatchesPage,
})

const KEY = ["theme-matches"]
const PERIODS = [
  {
    label: "Summarized in",
    options: [1, 3, 7, 14, 30].map((days) => ({
      value: String(days),
      label: days === 1 ? "The last day" : `The last ${days} days`,
    })),
  },
]

interface Decision {
  article: number
  themes: Pick<MatchedTheme, "slug" | "name">[]
  decision: ThemeDecision
}

function ThemeMatchesPage() {
  const queryClient = useQueryClient()
  const [days, setDays] = useState(3)
  // Articles stay where they are after the last decision, so it can still be changed
  const [decided, setDecided] = useState<Set<number>>(new Set())
  const key = [...KEY, days]
  const { data, error, isLoading, refetch } = useQuery({
    queryKey: key,
    queryFn: () => themeMatchesApi.read(days),
  })
  const { data: list } = useQuery({ queryKey: ["theme-list"], queryFn: themeListApi.read })
  const options = list ? themeOptions(list) : []

  // Whether the page may differ from what the server has
  const outdated = useRef(false)
  const { mutate: decide } = useMutation({
    mutationKey: KEY,
    mutationFn: ({ article, themes, decision }: Decision) =>
      themeMatchesApi.decide(article, themes.map((theme) => theme.slug), decision),
    // One after another, so the last click on a theme is the one that stays.
    scope: { id: "theme-matches" },
    onMutate: async ({ article, themes, decision }) => {
      const before = queryClient
        .getQueryData<ThemeMatches>(key)
        ?.articles.find((each) => each.content_id === article)
      const full = before && fittingThemes(before).length >= MAX_THEMES
      if (full || queryClient.isFetching({ queryKey: KEY })) outdated.current = true
      await queryClient.cancelQueries({ queryKey: KEY })
      queryClient.setQueryData<ThemeMatches>(
        key, (old) => old && withDecision(old, article, themes, decision)
      )
    },
    onError: (failure) => {
      toast.error(`The decision was not saved: ${failure.message}`)
      outdated.current = true
    },
    onSettled: () => {
      // Reading again before all decisions are saved would undo the later ones on the page.
      if (queryClient.isMutating({ mutationKey: KEY }) > 1) return
      // A month of articles is large, so it isn't read again after every decision.
      queryClient.invalidateQueries({
        queryKey: KEY,
        refetchType: outdated.current ? "active" : "none",
      })
      outdated.current = false
    },
  })

  const sections = data && groupMatches(data.articles, decided)
  const cards = (articles: MatchedArticle[], toCheck: boolean) => (
    <ArticleList
      articles={articles}
      render={(article) => (
        <ArticleCard
          key={article.content_id}
          article={article}
          options={options}
          onDecide={(themes, decision) => {
            if (toCheck) setDecided((old) => new Set(old).add(article.content_id))
            decide({ article: article.content_id, themes, decision })
          }}
        />
      )}
    />
  )

  return (
    <PageContainer title="Theme Matches" description="The themes of your new articles">
      <div className="mx-auto max-w-3xl space-y-8">
        <section className="space-y-3">
          <p>
            Every new article is compared with your{" "}
            <Link to="/theme-list" className="underline">theme list</Link>. Your decision always
            counts more than the model's.
          </p>
          {data && !data.compared && (
            <p>
              Until your <Link to="/theme-questions" className="underline">theme questions</Link>{" "}
              have decided on the model, it only suggests themes, and you decide on each.
            </p>
          )}
          <div className="sm:w-60">
            <NativeSelect
              id="period"
              label="Period"
              value={String(days)}
              onChange={(value) => {
                setDays(Number(value))
                setDecided(new Set())
              }}
              groups={PERIODS}
            />
          </div>
        </section>

        {isLoading && <Skeleton className="h-64 w-full" />}
        {error && (
          <div className="space-y-3">
            <p>The theme matches could not be loaded: {error.message}</p>
            <Button variant="outline" onClick={() => refetch()}>Try again</Button>
          </div>
        )}

        {sections && (
          <>
            {data.articles.length === 0 && <p>No single articles were summarized in this period.</p>}
            {(sections.open > 0 || sections.hidden > 0) && (
              <div className="space-y-1 text-sm">
                {sections.open > 0 && (
                  <p>
                    {count(sections.open)} not matched yet. New ones follow after the next summary
                    run.
                  </p>
                )}
                {sections.hidden > 0 && (
                  <p>
                    {count(sections.hidden)} hidden until you have answered all their{" "}
                    <Link to="/theme-questions" className="underline">theme questions</Link>, so
                    that the model doesn't influence your answers.
                  </p>
                )}
              </div>
            )}
            {sections.toCheck.length > 0 && (
              <section>
                <h2 className="text-xl font-semibold">To check ({sections.toCheck.length})</h2>
                {cards(sections.toCheck, true)}
              </section>
            )}
            {sections.done.length > 0 && (
              <details open={sections.toCheck.length === 0}>
                <summary className="cursor-pointer text-xl font-semibold">
                  Nothing to check ({sections.done.length})
                </summary>
                {cards(sections.done, false)}
              </details>
            )}
            {data.websites.length > 0 && <Websites websites={data.websites} />}
          </>
        )}
      </div>
    </PageContainer>
  )
}

function count(articles: number): string {
  return articles === 1 ? "1 article is" : `${articles} articles are`
}

const PAGE = 20

interface ArticleListProps {
  articles: MatchedArticle[]
  render: (article: MatchedArticle) => React.ReactNode
}

function ArticleList({ articles, render }: ArticleListProps) {
  const [shown, setShown] = useState(PAGE)
  return (
    <>
      <ul className="divide-y">{articles.slice(0, shown).map(render)}</ul>
      {articles.length > shown && (
        <Button variant="outline" onClick={() => setShown(shown + PAGE)}>
          Show more ({articles.length - shown} left)
        </Button>
      )}
    </>
  )
}

function Websites({ websites }: { websites: Website[] }) {
  return (
    <details>
      <summary className="cursor-pointer text-xl font-semibold">
        Originals by website ({websites.length})
      </summary>
      <p className="my-3">
        How many of the articles behind the news of roundups could be read. Articles in other
        languages or from rejected publications are left out.
      </p>
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b text-left">
            <th className="py-2 pr-2 font-medium">Website</th>
            <th className="px-2 text-right font-medium">Read</th>
            <th className="px-2 text-right font-medium">Not read</th>
            <th className="pl-2 text-right font-medium">Left out</th>
          </tr>
        </thead>
        <tbody>
          {websites.map((row) => (
            <tr key={row.website} className="border-b">
              <td className="py-2 pr-2 break-all">{row.website}</td>
              <td className="px-2 text-right">{row.read}</td>
              <td className="px-2 text-right">{row.not_read}</td>
              <td className="pl-2 text-right">{row.left_out}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </details>
  )
}
