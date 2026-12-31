import { Badge } from "@/components/ui/badge"
import type { SummaryPoint } from "@/types"

interface SummaryPointsProps {
  points: SummaryPoint[]
  /** Off where the reader judges themes: the model's choice would steer them */
  showThemes?: boolean
}

/** The points, ideas or news items of an article, in its own order. */
export function SummaryPoints({ points, showThemes = true }: SummaryPointsProps) {
  return (
    <ol className="list-outside list-decimal space-y-3 pl-6 leading-relaxed">
      {points.map((point, i) => (
        <li key={i} className="break-words">
          {point.url ? (
            <a
              href={point.url}
              target="_blank"
              rel="noopener noreferrer"
              className="font-medium underline underline-offset-4"
            >
              {point.title}
            </a>
          ) : (
            <span className="font-medium">{point.title}</span>
          )}
          {point.who && <span className="text-muted-foreground"> · {point.who}</span>}
          {point.detail && <p>{point.detail}</p>}
          {showThemes && point.themes.length > 0 && (
            <div className="mt-1 flex flex-wrap gap-1">
              {point.themes.map((theme, j) => (
                <Badge key={j} variant="outline" className="text-xs font-normal">{theme}</Badge>
              ))}
            </div>
          )}
        </li>
      ))}
    </ol>
  )
}
