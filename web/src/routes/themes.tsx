/**
 * Themes Page
 *
 * The map of the reader's themes: how often, when and where articles are about them.
 * The analyses behind the digests have their own view.
 *
 * Route: /themes, /themes?view=analyses
 */

import { useState } from "react"
import { createRoute, Link } from "@tanstack/react-router"
import { AlertTriangle, BarChart3, LayoutGrid, Network, Table2, RefreshCw, Loader2, CheckCircle, History, Clock } from "lucide-react"
import { toast } from "sonner"
import { formatDistanceToNow } from "date-fns"

import { Route as rootRoute } from "./__root"
import { PageContainer } from "@/components/layout"
import { ThemeMapView } from "@/components/theme-map/ThemeMapView"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import type { AnalysisListItem } from "@/lib/api/themes"
import { useBackgroundTasks } from "@/contexts/BackgroundTasksContext"
import { useAnalyzeThemes, useAnalysisById, useAnalysisStatus, useLatestAnalysis, useAnalysesList } from "@/hooks"
import {
  AnalyzeThemesDialog,
  type ThemeAnalysisParams,
} from "@/components/generation"
import { ThemeTableView, ThemeGraphView } from "@/components/themes"
import { publicationKey, themeKey } from "@/lib/theme-map"
import { formatUtcDay, parseUtc } from "@/lib/dates"
import { themeAreas } from "@/lib/theme-areas"

type ThemeView = "cards" | "table" | "graph"
type GraphTab = "network" | "timeline"

export const ThemesRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "themes",
  // What is shown has its own address, such as /themes?theme=ai-agents or ?analysis=12
  validateSearch: (search: Record<string, unknown>): ThemesSearch => {
    const analysis = Number(search.analysis)
    if (Number.isInteger(analysis) && analysis > 0) return { view: "analyses", analysis }
    if (search.view === "analyses") return { view: "analyses" }
    if (search.theme) return { theme: String(search.theme) }
    return search.publication ? { publication: String(search.publication) } : {}
  },
  component: ThemesPage,
})

interface ThemesSearch {
  view?: "analyses"
  analysis?: number
  theme?: string
  publication?: string
}

function ThemesPage() {
  const { view, theme, publication } = ThemesRoute.useSearch()
  const navigate = ThemesRoute.useNavigate()
  if (view === "analyses") return <AnalysesPage />
  return (
    <PageContainer
      title="Themes"
      description="How often, when and where your articles are about your themes"
    >
      <ThemesViews />
      <ThemeMapView
        selected={theme ? themeKey(theme) : publication ? publicationKey(publication) : null}
        onSelect={(search) => navigate({ search, resetScroll: false })}
      />
    </PageContainer>
  )
}

function ThemesViews() {
  const style =
    "rounded-md px-3 py-1.5 text-sm font-medium text-muted-foreground hover:text-foreground aria-[current=page]:bg-background aria-[current=page]:text-foreground aria-[current=page]:shadow-sm"
  const analyses = ThemesRoute.useSearch().view === "analyses"
  return (
    <nav aria-label="Views" className="bg-muted flex w-fit gap-1 rounded-lg p-1">
      <Link to="/themes" search={{}} className={style} aria-current={analyses ? undefined : "page"}>
        Map
      </Link>
      <Link
        to="/themes"
        search={{ view: "analyses" }}
        className={style}
        aria-current={analyses ? "page" : undefined}
      >
        Analyses
      </Link>
    </nav>
  )
}

function analyzedDays(item: AnalysisListItem): string {
  return item.start_date && item.end_date
    ? `${formatUtcDay(item.start_date, "MMM d")} – ${formatUtcDay(item.end_date, "MMM d, yyyy")}`
    : `Analysis #${item.id}`
}

/** What happened in an analysis without themes, or null if it has some. */
function whyNoThemes(item?: AnalysisListItem): string | null {
  if (!item) return null
  if (item.status === "failed") {
    return `${analyzedDays(item)} failed: ${item.error_message ?? "no reason was recorded"}.`
  }
  if (item.total_themes) return null
  return item.content_count
    ? `${analyzedDays(item)}: the model returned no themes for ${item.content_count} articles.`
    : `${analyzedDays(item)} had no summarized articles.`
}

function AnalysesPage() {
  const [showAnalyzeDialog, setShowAnalyzeDialog] = useState(false)
  const [currentAnalysisId] = useState<number | null>(null)
  const selectedHistoryId = ThemesRoute.useSearch().analysis ?? null
  const navigate = ThemesRoute.useNavigate()
  const setSelectedHistoryId = (id: number | null) =>
    navigate({ search: { view: "analyses", analysis: id ?? undefined } })
  const [view, setView] = useState<ThemeView>("cards")
  const [graphTab, setGraphTab] = useState<GraphTab>("network")
  const { addOperation } = useBackgroundTasks()
  const analyzeMutation = useAnalyzeThemes()
  const { data: analysisStatus } = useAnalysisStatus(currentAnalysisId)
  const { data: latestAnalysis, refetch: refetchLatest } = useLatestAnalysis()
  const { data: analysesList } = useAnalysesList(20)
  const { data: selectedAnalysis } = useAnalysisById(selectedHistoryId)

  // Use selected past analysis or latest
  const displayAnalysis = selectedHistoryId && selectedAnalysis && "themes" in selectedAnalysis
    ? selectedAnalysis
    : latestAnalysis

  // Check if we have a valid analysis result
  const hasAnalysis = displayAnalysis && "themes" in displayAnalysis

  const finished = (analysesList ?? []).filter((a) => ["completed", "failed"].includes(a.status))
  const withoutThemes = selectedHistoryId ? null : whyNoThemes(finished[0])

  const historyItems = finished.filter(
    (a) => !displayAnalysis || !("id" in displayAnalysis) || a.id !== displayAnalysis.id
  )

  const handleAnalyze = (params: ThemeAnalysisParams) => {
    setShowAnalyzeDialog(false)

    analyzeMutation.mutate(
      {
        start_date: params.start_date,
        end_date: params.end_date,
        max_themes: params.max_themes,
      },
      {
        onSuccess: (operation) => { addOperation(operation); toast.success("Theme analysis queued") },
        onError: (err) => {
          const errorMsg = err instanceof Error ? err.message : "Unknown error"
          toast.error(`Failed to analyze themes: ${errorMsg}`)
        },
      }
    )
  }

  return (
    <PageContainer
      title="Themes"
      description="The most important themes of a period, as the digests use them"
      actions={
        <div className="flex gap-2">
          <Button variant="outline" onClick={() => refetchLatest()}>
            <RefreshCw className="mr-2 h-4 w-4" />
            Refresh
          </Button>
          <Button
            variant={view === "cards" ? "default" : "outline"}
            onClick={() => setView("cards")}
          >
            <LayoutGrid className="mr-2 h-4 w-4" />
            Cards
          </Button>
          <Button
            variant={view === "table" ? "default" : "outline"}
            onClick={() => setView("table")}
          >
            <Table2 className="mr-2 h-4 w-4" />
            Table View
          </Button>
          <Button
            variant={view === "graph" ? "default" : "outline"}
            onClick={() => setView("graph")}
          >
            <Network className="mr-2 h-4 w-4" />
            Graph View
          </Button>
          <Button onClick={() => setShowAnalyzeDialog(true)}>
            <BarChart3 className="mr-2 h-4 w-4" />
            Analyze Themes
          </Button>
        </div>
      }
    >
      <ThemesViews />
      {withoutThemes && (
        <Alert variant={finished[0].status === "failed" ? "destructive" : "default"}>
          <AlertTriangle className="h-4 w-4" />
          <AlertTitle>The latest analysis has no themes</AlertTitle>
          <AlertDescription>
            {withoutThemes}
            {hasAnalysis && displayAnalysis.themes.length > 0 && " Below is the last one that found some."}
          </AlertDescription>
        </Alert>
      )}

      {/* Stats cards - show when we have analysis */}
      {hasAnalysis && (
        <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
          <Card>
            <CardHeader className="pb-2">
              <CardDescription>Total Themes</CardDescription>
              <CardTitle className="text-2xl">{displayAnalysis.total_themes}</CardTitle>
            </CardHeader>
          </Card>
          <Card>
            <CardHeader className="pb-2">
              <CardDescription>Emerging</CardDescription>
              <CardTitle className="text-2xl">{displayAnalysis.emerging_themes_count}</CardTitle>
            </CardHeader>
          </Card>
          <Card>
            <CardHeader className="pb-2">
              <CardDescription>Content Items Analyzed</CardDescription>
              <CardTitle className="text-2xl">{displayAnalysis.content_count}</CardTitle>
            </CardHeader>
          </Card>
          <Card>
            <CardHeader className="pb-2">
              <CardDescription>Top Theme</CardDescription>
              <CardTitle className="text-lg truncate">{displayAnalysis.top_theme ?? "N/A"}</CardTitle>
            </CardHeader>
          </Card>
        </div>
      )}

      <Card>
        <CardHeader>
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <BarChart3 className="h-5 w-5 text-muted-foreground" />
              <CardTitle>Theme Analysis</CardTitle>
            </div>
            {hasAnalysis && (
              <div className="flex items-center gap-2">
                {selectedHistoryId && (
                  <Button variant="ghost" size="sm" onClick={() => setSelectedHistoryId(null)}>
                    Back to latest
                  </Button>
                )}
                <Badge variant="outline" className="gap-1">
                  <CheckCircle className="h-3 w-3" />
                  {selectedHistoryId ? "Viewing past analysis" : `Last analyzed ${formatDistanceToNow(parseUtc(displayAnalysis.analysis_date), { addSuffix: true })}`}
                </Badge>
              </div>
            )}
          </div>
          <CardDescription>
            Explore patterns and connections across your newsletter content.
          </CardDescription>
        </CardHeader>
        <CardContent>
          {currentAnalysisId && analysisStatus?.status === "running" ? (
            <div className="flex h-96 items-center justify-center rounded-lg border border-dashed">
              <div className="text-center">
                <Loader2 className="mx-auto h-12 w-12 animate-spin text-muted-foreground/50" />
                <p className="mt-4 text-sm text-muted-foreground">
                  Analyzing themes...
                </p>
                <p className="text-xs text-muted-foreground">
                  This may take a few minutes
                </p>
              </div>
            </div>
          ) : hasAnalysis && displayAnalysis.themes.length > 0 ? (
            <>
              {view === "table" && (
                <ThemeTableView key={displayAnalysis.id} themes={displayAnalysis.themes} />
              )}
              {view === "graph" && (
                <ThemeGraphView
                  themes={displayAnalysis.themes}
                  activeTab={graphTab}
                  onTabChange={setGraphTab}
                />
              )}
              {view === "cards" && (
                <div className="space-y-4">
                  {displayAnalysis.themes.slice(0, 10).map((theme, idx) => (
                    <div key={idx} className="flex items-start gap-4 p-4 rounded-lg border">
                      <div className="flex-1">
                        <div className="flex items-center gap-2 mb-1">
                          <h3 className="font-medium">{theme.name}</h3>
                          <Badge variant="outline" className="text-xs">
                            {themeAreas(displayAnalysis.themes).of(theme)}
                          </Badge>
                          <Badge
                            variant={
                              theme.trend === "emerging"
                                ? "default"
                                : theme.trend === "growing"
                                  ? "secondary"
                                  : "outline"
                            }
                            className="text-xs capitalize"
                          >
                            {theme.trend}
                          </Badge>
                        </div>
                        <p className="text-sm text-muted-foreground">{theme.description}</p>
                        {theme.key_points.length > 0 && (
                          <ul className="mt-2 text-sm text-muted-foreground list-disc list-inside">
                            {theme.key_points.slice(0, 2).map((point, i) => (
                              <li key={i}>{point}</li>
                            ))}
                          </ul>
                        )}
                      </div>
                      <div className="text-right">
                        <div className="text-2xl font-bold">{Math.round(theme.relevance_score * 100)}%</div>
                        <div className="text-xs text-muted-foreground">relevance</div>
                      </div>
                    </div>
                  ))}
                  {displayAnalysis.themes.length > 10 && (
                    <p className="text-center text-sm text-muted-foreground">
                      + {displayAnalysis.themes.length - 10} more themes
                    </p>
                  )}
                </div>
              )}
            </>
          ) : (
            <div className="flex h-96 items-center justify-center rounded-lg border border-dashed">
              <div className="text-center">
                <Network className="mx-auto h-12 w-12 text-muted-foreground/50" />
                <p className="mt-2 text-sm text-muted-foreground">
                  No theme analysis yet
                </p>
                <p className="text-xs text-muted-foreground">
                  Click "Analyze Themes" to get started
                </p>
                <Button
                  className="mt-4"
                  size="sm"
                  onClick={() => setShowAnalyzeDialog(true)}
                >
                  <BarChart3 className="mr-2 h-4 w-4" />
                  Analyze Themes
                </Button>
              </div>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Analysis history */}
      {historyItems.length > 0 && (
        <Card>
          <CardHeader>
            <div className="flex items-center gap-2">
              <History className="h-5 w-5 text-muted-foreground" />
              <CardTitle>Analysis History</CardTitle>
            </div>
            <CardDescription>
              Previous theme analyses. Click to view.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <div className="space-y-2">
              {historyItems.map((item) => (
                <button
                  key={item.id}
                  disabled={item.status === "failed"}
                  title={item.error_message ?? undefined}
                  onClick={() => setSelectedHistoryId(item.id)}
                  className="flex w-full items-center justify-between rounded-lg border p-3 text-left transition-colors hover:bg-muted/50"
                >
                  <div className="flex items-center gap-3">
                    <Clock className="h-4 w-4 text-muted-foreground" />
                    <div>
                      <p className="text-sm font-medium">
                        {analyzedDays(item)}
                      </p>
                      <p className="text-xs text-muted-foreground">
                        {item.created_at
                          ? formatDistanceToNow(parseUtc(item.created_at), { addSuffix: true })
                          : "Unknown date"}
                      </p>
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    {item.status === "failed" && (
                      <Badge variant="destructive" className="text-xs">
                        Failed
                      </Badge>
                    )}
                    {item.status !== "failed" && item.total_themes != null && (
                      <Badge variant="secondary" className="text-xs">
                        {item.total_themes} themes
                      </Badge>
                    )}
                    {item.content_count != null && (
                      <Badge variant="outline" className="text-xs">
                        {item.content_count} items
                      </Badge>
                    )}
                  </div>
                </button>
              ))}
            </div>
          </CardContent>
        </Card>
      )}

      {/* Analyze themes dialog */}
      <AnalyzeThemesDialog
        open={showAnalyzeDialog}
        onOpenChange={setShowAnalyzeDialog}
        onAnalyze={handleAnalyze}
        isAnalyzing={analyzeMutation.isPending}
      />
    </PageContainer>
  )
}
