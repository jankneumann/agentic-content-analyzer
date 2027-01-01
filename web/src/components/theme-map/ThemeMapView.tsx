import { useMemo, useState } from "react"
import { Link } from "@tanstack/react-router"
import { keepPreviousData, useQuery } from "@tanstack/react-query"

import { NativeSelect } from "@/components/theme-list/NativeSelect"
import { SelectedEnd } from "@/components/theme-map/SelectedEnd"
import { ThemeMapGraph } from "@/components/theme-map/ThemeMapGraph"
import { ThemeWeeks } from "@/components/theme-map/ThemeWeeks"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Label } from "@/components/ui/label"
import { Skeleton } from "@/components/ui/skeleton"
import { themeMapApi, type ThemeMapData } from "@/lib/api/theme-map"
import { buildThemeMap, mapAreas, publicationKey, themeKey } from "@/lib/theme-map"

const PERIODS = [
  {
    label: "Published in",
    options: [4, 12, 26, 52].map((weeks) => ({
      value: String(weeks),
      label: `The last ${weeks} weeks`,
    })),
  },
]

interface ThemeMapViewProps {
  /** Key of a theme or publication */
  selected: string | null
  onSelect: (search: { theme?: string; publication?: string }) => void
}

/** The reader's themes: how they connect, when they come up and who writes about them. */
export function ThemeMapView({ selected, onSelect }: ThemeMapViewProps) {
  const [weeks, setWeeks] = useState(12)
  const [area, setArea] = useState("")
  const [publications, setPublications] = useState(false)
  const [suggestedChoice, setSuggested] = useState<boolean | null>(null)
  const { data, error, isLoading, refetch } = useQuery({
    queryKey: ["theme-map", weeks],
    queryFn: () => themeMapApi.read(weeks),
    placeholderData: keepPreviousData,
  })
  // Before the model comparison there is hardly anything but suggestions
  const suggested = suggestedChoice ?? (data ? !data.compared : false)
  const areas = useMemo(() => mapAreas(data?.themes ?? []), [data])

  if (data?.themes.length === 0) {
    return (
      <p className="mt-4">
        You have no approved <Link to="/theme-list" className="underline">theme list</Link> yet.
        The map shows the themes on it.
      </p>
    )
  }
  return (
    <div className="mt-4 space-y-4">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
        <div className="w-full sm:w-48">
          <NativeSelect
            id="weeks"
            label="Period"
            value={String(weeks)}
            onChange={(value) => setWeeks(Number(value))}
            groups={PERIODS}
          />
        </div>
        <div className="w-full sm:w-48">
          <NativeSelect
            id="area"
            label="Area"
            value={area}
            onChange={setArea}
            empty="All areas"
            groups={[{ label: "Areas", options: areas.map(({ name }) => ({ value: name, label: name })) }]}
          />
        </div>
        <Choice id="suggested" checked={suggested} onChange={setSuggested}>
          Include likely themes you haven't decided on
        </Choice>
        <Choice id="publications" checked={publications} onChange={setPublications}>
          Show publications
        </Choice>
      </div>
      {isLoading && <Skeleton className="h-96 w-full" />}
      {error && (
        <div className="space-y-3">
          <p>The themes could not be loaded: {error.message}</p>
          <Button variant="outline" onClick={() => refetch()}>Try again</Button>
        </div>
      )}
      {data && !error && (
        <LoadedMap
          data={data}
          areas={areas}
          area={area}
          suggested={suggested}
          publications={publications}
          selected={selected}
          onSelect={onSelect}
        />
      )}
    </div>
  )
}

interface LoadedMapProps extends ThemeMapViewProps {
  data: ThemeMapData
  areas: { name: string; color: string }[]
  area: string
  suggested: boolean
  publications: boolean
}

function LoadedMap({
  data,
  areas,
  area,
  suggested,
  publications,
  selected,
  onSelect,
}: LoadedMapProps) {
  const map = useMemo(
    () => buildThemeMap(data, { suggested, publications, area }),
    [data, suggested, publications, area]
  )
  const names = new Map([
    ...data.themes.map((theme) => [themeKey(theme.slug), theme.name] as const),
    ...data.articles.flatMap(({ publication }) =>
      publication ? [[publicationKey(publication), publication] as const] : []
    ),
  ])
  const select = (key: string | null) => {
    const theme = data.themes.find(({ slug }) => themeKey(slug) === key)
    if (theme) onSelect({ theme: theme.slug })
    else onSelect(key ? { publication: names.get(key) } : {})
  }
  const name = selected && names.get(selected)

  return (
    <>
      <p className="text-muted-foreground text-sm">
        {map.articles.length} of {data.single_articles} articles have a theme here.
        {data.not_matched > 0 && ` ${data.not_matched} are not matched yet.`}
        {data.hidden > 0 && (
          <>
            {` ${data.hidden} are hidden until you have answered their `}
            <Link to="/theme-questions" className="underline">theme questions</Link>.
          </>
        )}{" "}
        You decide on themes under <Link to="/theme-matches" className="underline">Theme Matches</Link>.
      </p>

      {map.themes.length === 0 ? (
        <p>No article of this period has a theme yet.</p>
      ) : (
        <>
          <div className={name ? "grid gap-6 lg:grid-cols-[1fr_22rem]" : undefined}>
            <div className="bg-card min-w-0 self-start rounded-lg border p-3">
              <ThemeMapGraph map={map} areas={areas} selected={selected} onSelect={select} />
            </div>
            {name && (
              <div className="bg-card min-w-0 rounded-lg border p-4 lg:max-h-[42rem] lg:overflow-y-auto">
                <SelectedEnd
                  key={selected}
                  map={map}
                  selected={selected}
                  name={name}
                  onSelect={select}
                />
              </div>
            )}
          </div>
          <p className="text-muted-foreground text-sm">
            A larger circle has more articles. Lines connect themes that are often in the same
            articles; only the strongest are drawn. Select a theme to see its articles.
          </p>
          <section className="bg-card space-y-3 rounded-lg border p-4">
            <h2 className="text-lg font-semibold">Articles by week</h2>
            <ThemeWeeks
              map={map}
              start={data.start}
              weeks={data.weeks}
              selected={selected}
              onSelect={select}
            />
          </section>
        </>
      )}
    </>
  )
}

interface ChoiceProps {
  id: string
  checked: boolean
  onChange: (checked: boolean) => void
  children: React.ReactNode
}

function Choice({ id, checked, onChange, children }: ChoiceProps) {
  return (
    <div className="flex items-center gap-2">
      <Checkbox id={id} checked={checked} onCheckedChange={(value) => onChange(value === true)} />
      <Label htmlFor={id}>{children}</Label>
    </div>
  )
}
