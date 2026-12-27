/**
 * Theme List Page
 *
 * The reader's list of themes in areas and groups. A proposed list is edited
 * and approved here; nothing else uses it before that.
 *
 * Route: /theme-list
 */

import { useMemo, useState } from "react"
import { createRoute } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Pencil, Plus } from "lucide-react"
import { toast } from "sonner"

import { Route as rootRoute } from "./__root"
import { PageContainer } from "@/components/layout"
import { GroupDialog, type GroupTarget } from "@/components/theme-list/GroupDialog"
import { ThemeDialog } from "@/components/theme-list/ThemeDialog"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Skeleton } from "@/components/ui/skeleton"
import { themeListApi, type ListedTheme } from "@/lib/api/theme-list"
import { filterThemeList } from "@/lib/theme-list"

export const ThemeListRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "theme-list",
  component: ThemeListPage,
})

type OpenDialog =
  | { kind: "theme"; theme?: ListedTheme; groupId?: number }
  | { kind: "group"; target: GroupTarget }
  | { kind: "approve" }

const plural = (count: number, word: string) => `${count} ${word}${count === 1 ? "" : "s"}`

function ThemeListPage() {
  const queryClient = useQueryClient()
  const { data: list, error, isLoading, refetch } = useQuery({
    queryKey: ["theme-list"],
    queryFn: themeListApi.read,
  })
  const [dialog, setDialog] = useState<OpenDialog | null>(null)
  const [search, setSearch] = useState("")
  const shown = useMemo(() => list && filterThemeList(list, search), [list, search])

  const mutation = useMutation({
    mutationFn: ({ action }: { action: () => Promise<unknown>; done: string }) => action(),
    onSuccess: (_, { done }) => {
      setDialog(null)
      toast.success(done)
    },
    // The dialog stays open, so nothing typed is lost.
    onError: (failure) => toast.error(failure.message),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["theme-list"] }),
  })
  const run = (action: () => Promise<unknown>, done: string) => mutation.mutate({ action, done })

  const markProposed =
    !!list &&
    [...list.areas.flatMap((area) => area.groups), { themes: list.ungrouped }].some((group) =>
      group.themes.some((theme) => theme.status !== "proposed")
    )
  const isEmpty = list && list.areas.length === 0 && list.ungrouped.length === 0
  const nothingFound = search.trim() && shown && shown.areas.length === 0 && shown.ungrouped.length === 0

  return (
    <PageContainer
      title="Theme List"
      description="The themes articles are filed under, in areas and groups"
      actions={
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" onClick={() => setDialog({ kind: "group", target: { name: "" } })}>
            <Plus className="mr-2 h-4 w-4" />
            Area
          </Button>
          <Button onClick={() => setDialog({ kind: "theme" })} disabled={!list}>
            <Plus className="mr-2 h-4 w-4" />
            Theme
          </Button>
        </div>
      }
    >
      <div className="space-y-6">
      {isLoading && <Skeleton className="h-64 w-full" />}
      {error && (
        <div className="space-y-3">
          <p>The theme list could not be loaded: {error.message}</p>
          <Button variant="outline" onClick={() => refetch()}>Try again</Button>
        </div>
      )}
      {isEmpty && (
        <p className="text-muted-foreground">
          There are no themes yet. Add them here, or have a list proposed from your summaries
          with <code>aca kb propose-themes</code>.
        </p>
      )}

      {list && list.proposed_count > 0 && (
        <div className="bg-muted flex flex-col gap-3 rounded-lg p-4 sm:flex-row sm:items-center sm:justify-between">
          <p>
            <strong>{plural(list.proposed_count, "proposed theme")}.</strong> Edit the list until it
            suits you, then approve it. Nothing uses these themes before that.
          </p>
          <Button className="shrink-0" onClick={() => setDialog({ kind: "approve" })}>Approve list</Button>
        </div>
      )}

      {shown && !isEmpty && (
        <>
          <Input
            type="search"
            aria-label="Search themes"
            placeholder="Search names and definitions"
            className="max-w-md"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
          />
          {nothingFound && <p className="text-muted-foreground">No theme contains &ldquo;{search.trim()}&rdquo;.</p>}
          <div className="space-y-10">
            {shown.areas.map((area) => (
              <section key={area.id} aria-label={area.name}>
                <div className="flex items-center gap-1 border-b pb-2">
                  <h2 className="text-xl font-semibold">{area.name}</h2>
                  <Button
                    size="icon" variant="ghost" aria-label={`Edit area ${area.name}`}
                    onClick={() => setDialog({ kind: "group", target: { id: area.id, name: area.name, isEmpty: area.groups.length === 0 && !search.trim() } })}
                  >
                    <Pencil className="h-4 w-4" />
                  </Button>
                  <Button
                    size="sm" variant="ghost" className="ml-auto" aria-label={`Add group to ${area.name}`}
                    onClick={() => setDialog({ kind: "group", target: { name: "", areaId: area.id } })}
                  >
                    <Plus className="mr-1 h-4 w-4" />
                    Group
                  </Button>
                </div>
                <div className="mt-4 grid items-start gap-x-8 gap-y-6 xl:grid-cols-2">
                  {area.groups.map((group) => (
                    <div key={group.id}>
                      <div className="flex items-center gap-1">
                        <h3 className="font-medium">{group.name}</h3>
                        <Button
                          size="icon" variant="ghost" aria-label={`Edit group ${group.name}`}
                          onClick={() => setDialog({ kind: "group", target: { id: group.id, name: group.name, areaId: area.id, isEmpty: group.themes.length === 0 } })}
                        >
                          <Pencil className="h-4 w-4" />
                        </Button>
                        <Button
                          size="icon" variant="ghost" aria-label={`Add theme to ${group.name}`}
                          onClick={() => setDialog({ kind: "theme", groupId: group.id })}
                        >
                          <Plus className="h-4 w-4" />
                        </Button>
                      </div>
                      <Themes themes={group.themes} markProposed={markProposed} onOpen={(theme) => setDialog({ kind: "theme", theme })} />
                    </div>
                  ))}
                </div>
                {area.groups.length === 0 && <p className="text-muted-foreground mt-3 text-sm">No groups yet.</p>}
              </section>
            ))}
            {shown.ungrouped.length > 0 && (
              <section aria-label="Not grouped yet">
                <h2 className="border-b pb-2 text-xl font-semibold">Not grouped yet</h2>
                <Themes themes={shown.ungrouped} markProposed={markProposed} onOpen={(theme) => setDialog({ kind: "theme", theme })} />
              </section>
            )}
          </div>
        </>
      )}

      </div>

      {list && dialog?.kind === "theme" && (
        <ThemeDialog list={list} theme={dialog.theme} groupId={dialog.groupId} busy={mutation.isPending} run={run} onClose={() => setDialog(null)} />
      )}
      {list && dialog?.kind === "group" && (
        <GroupDialog list={list} target={dialog.target} busy={mutation.isPending} run={run} onClose={() => setDialog(null)} />
      )}
      {list && dialog?.kind === "approve" && (
        <Dialog open onOpenChange={(open) => !open && setDialog(null)}>
          <DialogContent className="sm:max-w-md">
            <DialogHeader>
              <DialogTitle>Approve {plural(list.proposed_count, "theme")}?</DialogTitle>
              <DialogDescription>
                They become active. You can still rename, move, merge and remove themes, but the
                list can&rsquo;t be proposed again.
              </DialogDescription>
            </DialogHeader>
            <DialogFooter>
              <Button variant="outline" onClick={() => setDialog(null)}>Cancel</Button>
              <Button disabled={mutation.isPending} onClick={() => run(themeListApi.approve, "Theme list approved")}>
                Approve
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      )}
    </PageContainer>
  )
}

interface ThemesProps {
  themes: ListedTheme[]
  /** Pointless while the whole list is proposed. */
  markProposed: boolean
  onOpen: (theme: ListedTheme) => void
}

function Themes({ themes, markProposed, onOpen }: ThemesProps) {
  if (themes.length === 0) return <p className="text-muted-foreground py-2 text-sm">No themes yet.</p>
  return (
    <ul className="divide-y">
      {themes.map((theme) => (
        <li key={theme.slug}>
          <button
            type="button"
            className="hover:bg-muted/60 focus-visible:ring-ring w-full rounded-sm px-2 py-3 text-left focus-visible:ring-2 focus-visible:outline-none"
            onClick={() => onOpen(theme)}
          >
            <span className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
              <span className="font-medium">{theme.name}</span>
              {markProposed && theme.status === "proposed" && <Badge variant="outline">Proposed</Badge>}
              {theme.mention_count > 0 && (
                <span className="text-muted-foreground text-sm">{plural(theme.mention_count, "article")}</span>
              )}
            </span>
            {theme.definition && <span className="mt-1 block text-sm">{theme.definition}</span>}
            {theme.other_names.length > 0 && (
              <span className="text-muted-foreground mt-1 line-clamp-2 block text-sm">
                Also: {theme.other_names.join(", ")}
              </span>
            )}
          </button>
        </li>
      ))}
    </ul>
  )
}
