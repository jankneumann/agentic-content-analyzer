/**
 * A summary, for reading
 *
 * Used both in the dialog on the Summaries page and on a summary's own page.
 */

import { Link } from "@tanstack/react-router"
import { ExternalLink, FileText } from "lucide-react"

import { SummaryPoints } from "@/components/reading/SummaryPoints"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { useNewTabProps } from "@/hooks/use-pointer-hover"
import { pointsHeading } from "@/lib/summary-points"
import type { Summary } from "@/types"

export function SummaryReader({ summary }: { summary: Summary }) {
  const newTabProps = useNewTabProps()

  return (
    <div className="mx-auto max-w-5xl space-y-6 py-4">
      <div className="flex flex-wrap gap-2">
        <Button variant="outline" size="sm" asChild>
          <Link
            to="/contents/$id"
            params={{ id: String(summary.content_id) }}
            {...newTabProps}
          >
            <FileText className="mr-2 h-4 w-4" />
            Read article
          </Link>
        </Button>
        {/^https?:\/\//.test(summary.source_url ?? "") && (
          <Button variant="outline" size="sm" asChild>
            <a
              href={summary.source_url!}
              target="_blank"
              rel="noopener noreferrer"
            >
              <ExternalLink className="mr-2 h-4 w-4" />
              View original
            </a>
          </Button>
        )}
      </div>

      <section>
        <SectionHeading>Executive Summary</SectionHeading>
        <p className="leading-relaxed whitespace-pre-wrap">
          {summary.executive_summary}
        </p>
      </section>

      {summary.points && summary.points.length > 0 && (
        <section>
          <SectionHeading>{pointsHeading(summary.structure)}</SectionHeading>
          <SummaryPoints points={summary.points} />
        </section>
      )}

      {(summary.key_themes?.length ?? 0) > 0 && (
        <section>
          <SectionHeading>Key Themes</SectionHeading>
          <div className="flex flex-wrap gap-2">
            {summary.key_themes.map((theme, i) => (
              <Badge key={i} variant="secondary">
                {theme}
              </Badge>
            ))}
          </div>
        </section>
      )}

      <ListSection
        title="Strategic Insights"
        items={summary.strategic_insights}
      />
      <ListSection title="Technical Details" items={summary.technical_details} />
      <ListSection title="Actionable Items" items={summary.actionable_items} />

      <div className="grid grid-cols-1 gap-4 border-t pt-4 text-sm sm:grid-cols-3">
        <div>
          <span className="text-muted-foreground">Model:</span>{" "}
          <span className="font-medium">{summary.model_used}</span>
        </div>
        <div>
          <span className="text-muted-foreground">Processing:</span>{" "}
          <span className="font-medium">
            {summary.processing_time_seconds?.toFixed(1) ?? "?"}s
          </span>
        </div>
        <div>
          <span className="text-muted-foreground">Tokens:</span>{" "}
          <span className="font-medium">
            {summary.token_usage?.toLocaleString() ?? "?"}
          </span>
        </div>
      </div>
    </div>
  )
}

function SectionHeading({ children }: { children: string }) {
  return (
    <h2 className="text-muted-foreground mb-2 text-sm font-medium">
      {children}
    </h2>
  )
}

function ListSection({ title, items }: { title: string; items?: string[] }) {
  if (!items?.length) return null
  return (
    <section>
      <SectionHeading>{title}</SectionHeading>
      <ul className="list-outside list-disc space-y-2 pl-5 leading-relaxed">
        {items.map((item, i) => (
          <li key={i}>{item}</li>
        ))}
      </ul>
    </section>
  )
}
