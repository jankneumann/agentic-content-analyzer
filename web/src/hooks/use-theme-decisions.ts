import { useRef } from "react"
import { useMutation, useQueryClient, type QueryKey } from "@tanstack/react-query"
import { toast } from "sonner"

import { themeMatchesApi, type ArticleThemes, type ThemeDecision } from "@/lib/api/theme-matches"
import { fittingThemes, MAX_THEMES, withDecision, type ChosenTheme } from "@/lib/theme-matches"

/** Starts the key of every query that contains theme matches */
export const THEME_MATCHES_KEY = ["theme-matches"]

interface Decision {
  article: number
  themes: ChosenTheme[]
  decision: ThemeDecision
}

type Change = <A extends ArticleThemes>(article: A) => A

/**
 * Saves decisions, and shows them at once in the data of the query `key`: `update` finds the
 * article with that ID there and passes it to `change`.
 */
export function useThemeDecisions<T>(
  key: QueryKey,
  update: (data: T, id: number, change: Change) => T
) {
  const queryClient = useQueryClient()
  // Whether the page may differ from what the server has
  const outdated = useRef(false)
  const { mutate } = useMutation({
    mutationKey: THEME_MATCHES_KEY,
    mutationFn: ({ article, themes, decision }: Decision) =>
      themeMatchesApi.decide(article, themes.map((theme) => theme.slug), decision),
    // One after another, so the last click on a theme is the one that stays.
    scope: { id: "theme-matches" },
    onMutate: async ({ article: id, themes, decision }) => {
      const change: Change = (article) => {
        if (fittingThemes(article).length >= MAX_THEMES) outdated.current = true
        return withDecision(article, themes, decision)
      }
      if (queryClient.isFetching({ queryKey: THEME_MATCHES_KEY })) outdated.current = true
      await queryClient.cancelQueries({ queryKey: THEME_MATCHES_KEY })
      queryClient.setQueryData<T>(key, (old) => old && update(old, id, change))
    },
    onError: (failure) => {
      toast.error(`The decision was not saved: ${failure.message}`)
      outdated.current = true
    },
    onSettled: () => {
      // Reading again before all decisions are saved would undo the later ones on the page.
      if (queryClient.isMutating({ mutationKey: THEME_MATCHES_KEY }) > 1) return
      // A month of articles is large, so it isn't read again after every decision.
      queryClient.invalidateQueries({
        queryKey: THEME_MATCHES_KEY,
        refetchType: outdated.current ? "active" : "none",
      })
      outdated.current = false
    },
  })
  return mutate
}
