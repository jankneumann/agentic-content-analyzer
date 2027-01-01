import { useMemo, useState } from "react"
import {
  forceLink,
  forceManyBody,
  forceSimulation,
  forceX,
  forceY,
  type SimulationNodeDatum,
} from "d3-force"

import { NOT_GROUPED, publicationKey, themeKey, type ThemeMap } from "@/lib/theme-map"

const WIDTH = 960
const HEIGHT = 620
/** More names can't be read */
const MOST_THEMES = 40
/** Height of the name below a mark */
const NAME = 20

interface Node extends SimulationNodeDatum {
  key: string
  name: string
  articles: number
  radius: number
  color: string
  publication: boolean
}

interface ThemeMapGraphProps {
  map: ThemeMap
  areas: { name: string; color: string }[]
  selected: string | null
  onSelect: (key: string | null) => void
}

/** Themes as circles, publications as squares. Lines connect those that share articles. */
export function ThemeMapGraph({ map, areas, selected, onSelect }: ThemeMapGraphProps) {
  const [hovered, setHovered] = useState<string | null>(null)
  const { nodes, lines } = useMemo(() => layOut(map, areas), [map, areas])
  const active = hovered ?? (nodes.some((node) => node.key === selected) ? selected : null)
  const near = new Set(
    lines.filter(({ ends }) => active && ends.includes(active)).flatMap(({ ends }) => ends)
  )
  const faded = (key: string) => active !== null && key !== active && !near.has(key)

  return (
    <div>
      <div className="overflow-x-auto">
        <svg
          viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
          className="w-full min-w-[720px]"
          role="group"
          aria-label="Themes and how often they share articles"
        >
          {lines.map(({ ends, articles, strength, from, to }) => (
            <line
              key={ends.join()}
              x1={from.x}
              y1={from.y}
              x2={to.x}
              y2={to.y}
              stroke="var(--muted-foreground)"
              strokeWidth={1 + 5 * strength}
              strokeOpacity={active === null ? 0.35 : ends.includes(active) ? 0.8 : 0.06}
            >
              <title>{`${from.name} and ${to.name}: ${count(articles)} in common`}</title>
            </line>
          ))}
          {nodes.map((node) => (
            <g
              key={node.key}
              role="button"
              tabIndex={0}
              aria-pressed={node.key === selected}
              aria-label={`${node.name}, ${count(node.articles)}`}
              transform={`translate(${node.x},${node.y})`}
              opacity={faded(node.key) ? 0.2 : 1}
              className="group cursor-pointer outline-none"
              onClick={() => onSelect(node.key === selected ? null : node.key)}
              onKeyDown={(event) => {
                if (event.key !== "Enter" && event.key !== " ") return
                event.preventDefault()
                onSelect(node.key === selected ? null : node.key)
              }}
              onPointerEnter={(event) => event.pointerType === "mouse" && setHovered(node.key)}
              onPointerLeave={() => setHovered(null)}
            >
              <title>{`${node.name}: ${count(node.articles)}`}</title>
              {/* Easier to hit than a small mark */}
              <circle r={Math.max(node.radius, 14)} fill="transparent" />
              <rect
                x={-node.radius}
                y={-node.radius}
                width={2 * node.radius}
                height={2 * node.radius}
                rx={node.publication ? 2 : node.radius}
                fill={node.color}
                stroke={node.key === selected ? "var(--foreground)" : "var(--card)"}
                strokeWidth={node.key === selected ? 3 : 2}
                className="group-focus-visible:stroke-ring"
              />
              <text
                y={node.radius + 13}
                textAnchor="middle"
                fontSize={12}
                fontWeight={node.key === selected ? 600 : 400}
                fill="var(--foreground)"
                stroke="var(--card)"
                strokeWidth={3}
                paintOrder="stroke"
              >
                {short(node.name)}
              </text>
            </g>
          ))}
        </svg>
      </div>
      <ul className="text-muted-foreground flex flex-wrap justify-center gap-x-4 gap-y-1 text-xs">
        {areas
          .filter(({ name }) => map.themes.some((theme) => (theme.area ?? NOT_GROUPED) === name))
          .map(({ name, color }) => (
            <li key={name} className="flex items-center gap-1.5">
              <span className="size-2.5 shrink-0 rounded-full" style={{ background: color }} />
              {name}
            </li>
          ))}
        {map.publications.length > 0 && (
          <li className="flex items-center gap-1.5">
            <span className="bg-foreground/60 size-2.5 shrink-0 rounded-[2px]" />
            Publications
          </li>
        )}
      </ul>
      {map.themes.length > MOST_THEMES && (
        <p className="text-muted-foreground mt-2 text-center text-xs">
          The {MOST_THEMES} most frequent of {map.themes.length} themes. All are in the table below.
        </p>
      )}
    </div>
  )
}

function layOut(map: ThemeMap, areas: ThemeMapGraphProps["areas"]) {
  const colors = new Map(areas.map(({ name, color }) => [name, color]))
  const themes = map.themes.slice(0, MOST_THEMES)
  const most = Math.max(1, ...themes.map((theme) => theme.total))
  const radius = (articles: number) => 5 + 19 * Math.sqrt(Math.min(1, articles / most))
  const nodes: Node[] = [
    ...themes.map((theme) => ({
      key: themeKey(theme.slug),
      name: theme.name,
      articles: theme.total,
      radius: radius(theme.total),
      color: colors.get(theme.area ?? NOT_GROUPED) ?? "var(--muted-foreground)",
      publication: false,
    })),
    ...map.publications.map(({ name, total }) => ({
      key: publicationKey(name),
      name,
      articles: total,
      radius: 7,
      color: "color-mix(in srgb, var(--foreground) 60%, var(--card))",
      publication: true,
    })),
  ]
  const byKey = new Map(nodes.map((node) => [node.key, node]))
  const drawn = map.connections.filter(({ ends }) => ends.every((end) => byKey.has(end)))

  // d3 places the nodes the same way for the same data
  const simulation = forceSimulation(nodes)
    .force(
      "link",
      forceLink<Node, { source: string; target: string; strength: number }>(
        drawn.map(({ ends, strength }) => ({ source: ends[0], target: ends[1], strength }))
      )
        .id((node) => node.key)
        .distance(90)
        .strength((link) => 0.1 + 0.5 * link.strength)
    )
    .force("apart", forceManyBody().strength(-260))
    .force("x", forceX(WIDTH / 2).strength(0.05))
    .force("y", forceY(HEIGHT / 2).strength(0.1))
    .stop()
  simulation.tick(300)
  const placed = nodes as Placed[]
  for (let step = 0; step < 200; step++) {
    separate(placed)
    for (const node of placed) {
      const side = halfWidth(node)
      node.x = Math.min(WIDTH - side, Math.max(side, node.x))
      node.y = Math.min(HEIGHT - node.radius - NAME, Math.max(node.radius + 4, node.y))
    }
  }
  return {
    nodes,
    lines: drawn.map((connection) => ({
      ...connection,
      from: byKey.get(connection.ends[0])!,
      to: byKey.get(connection.ends[1])!,
    })),
  }
}

type Placed = Node & { x: number; y: number }

/** Move marks apart whose names would overlap, in the direction that takes less. */
function separate(nodes: Placed[]) {
  nodes.forEach((a, index) => {
    for (const b of nodes.slice(index + 1)) {
      const dx = b.x - a.x
      const dy = b.y - a.y
      const overX = halfWidth(a) + halfWidth(b) - Math.abs(dx)
      const overY = a.radius + b.radius + NAME - Math.abs(dy)
      if (overX <= 0 || overY <= 0) continue
      if (overX < overY) {
        const move = (Math.sign(dx) || 1) * (overX / 2)
        a.x -= move
        b.x += move
      } else {
        const move = (Math.sign(dy) || 1) * (overY / 2)
        a.y -= move
        b.y += move
      }
    }
  })
}

const halfWidth = (node: Node) => Math.max(node.radius, short(node.name).length * 3.4) + 4

const short = (name: string) => (name.length > 28 ? `${name.slice(0, 27)}…` : name)

const count = (articles: number) => (articles === 1 ? "1 article" : `${articles} articles`)
