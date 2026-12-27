/**
 * A digest, for reading
 *
 * Every part can be collapsed, and part headings stay visible while
 * scrolling. Citations link to summaries; each source lists the sections
 * that cite it, which jump back to that place in the digest.
 *
 * Used both in the dialog on the Digests page and on a digest's own page.
 */

import * as React from "react"
import { flushSync } from "react-dom"
import {
  Check,
  ChevronDown,
  ChevronRight,
  Copy,
  Cpu,
  FileText,
  Lightbulb,
  ListChecks,
  MessageSquare,
  Newspaper,
  TrendingUp,
} from "lucide-react"

import { ArticleLink } from "./ArticleLink"
import { CitedText } from "./CitedText"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible"
import {
  DIGEST_GROUPS,
  digestArticleIds,
  findCitingSections,
  type CitingSection,
  type DigestGroupKey,
} from "@/lib/citations"
import { cn } from "@/lib/utils"
import type { DigestDetail, DigestSection, DigestSource } from "@/types"

const GROUP_ICONS: Record<DigestGroupKey, React.ReactNode> = {
  strategic: <Lightbulb className="h-4 w-4" />,
  technical: <Cpu className="h-4 w-4" />,
  trends: <TrendingUp className="h-4 w-4" />,
}

type PartKey = DigestGroupKey | "recommendations" | "sources"
const ALL_PARTS: PartKey[] = [
  "strategic",
  "technical",
  "trends",
  "recommendations",
  "sources",
]

const sectionId = (group: DigestGroupKey, index: number) =>
  `digest-${group}-${index}`

export function DigestReader({ digest }: { digest: DigestDetail }) {
  const [closedParts, setClosedParts] = React.useState<ReadonlySet<PartKey>>(
    new Set()
  )
  const knownIds = React.useMemo(() => digestArticleIds(digest), [digest])
  const citingSections = React.useMemo(
    () => findCitingSections(digest, knownIds),
    [digest, knownIds]
  )

  const partProps = (key: PartKey) => ({
    isOpen: !closedParts.has(key),
    onOpenChange: (open: boolean) =>
      setClosedParts((prev) => {
        const next = new Set(prev)
        if (open) next.delete(key)
        else next.add(key)
        return next
      }),
  })

  const goToSection = (section: CitingSection) => {
    // The section must be on the page before it can be scrolled to
    flushSync(() => partProps(section.group).onOpenChange(true))
    const element = document.getElementById(
      sectionId(section.group, section.index)
    )
    element?.scrollIntoView({ block: "start" })
    element?.focus({ preventScroll: true })
  }

  const recommendations = Object.entries(
    digest.actionable_recommendations ?? {}
  ).filter(([, items]) => items?.length)
  const sources = digest.sources ?? []
  const allClosed = closedParts.size === ALL_PARTS.length

  return (
    <div className="mx-auto max-w-5xl space-y-6 py-4">
      <div className="grid grid-cols-2 gap-4 text-sm md:grid-cols-4">
        <div>
          <span className="text-muted-foreground">Content Items:</span>{" "}
          <span className="font-medium">{digest.newsletter_count}</span>
        </div>
        <div>
          <span className="text-muted-foreground">Model:</span>{" "}
          <span className="font-medium">{digest.model_used}</span>
        </div>
        <div>
          <span className="text-muted-foreground">Revisions:</span>{" "}
          <span className="font-medium">{digest.revision_count}</span>
        </div>
        <div>
          <span className="text-muted-foreground">Status:</span>{" "}
          <Badge variant="secondary">{digest.status}</Badge>
        </div>
      </div>

      <section>
        <h2 className="mb-2 flex items-center gap-2 font-semibold">
          <FileText className="h-4 w-4" />
          Executive Overview
        </h2>
        <p className="leading-relaxed whitespace-pre-wrap">
          <CitedText text={digest.executive_overview} knownIds={knownIds} />
        </p>
      </section>

      <div className="flex justify-end">
        <Button
          variant="ghost"
          size="sm"
          onClick={() => setClosedParts(new Set(allClosed ? [] : ALL_PARTS))}
        >
          {allClosed ? "Expand all" : "Collapse all"}
        </Button>
      </div>

      {DIGEST_GROUPS.map(({ key, field, label }) => (
        <DigestPart
          key={key}
          title={label}
          count={digest[field]?.length ?? 0}
          icon={GROUP_ICONS[key]}
          {...partProps(key)}
        >
          {digest[field]?.length ? (
            digest[field].map((section, i) => (
              <SectionCard
                key={i}
                id={sectionId(key, i)}
                section={section}
                knownIds={knownIds}
              />
            ))
          ) : (
            <p className="text-muted-foreground py-4 text-center text-sm">
              No items in this section
            </p>
          )}
        </DigestPart>
      ))}

      {recommendations.length > 0 && (
        <DigestPart
          title="Actionable Recommendations"
          count={recommendations.reduce(
            (sum, [, items]) => sum + (items?.length ?? 0),
            0
          )}
          icon={<ListChecks className="h-4 w-4" />}
          {...partProps("recommendations")}
        >
          {recommendations.map(([role, items]) => (
            <RoleRecommendations
              key={role}
              role={role}
              items={items ?? []}
              knownIds={knownIds}
            />
          ))}
        </DigestPart>
      )}

      {sources.length > 0 && (
        <DigestPart
          title="Sources"
          count={sources.length}
          icon={<Newspaper className="h-4 w-4" />}
          {...partProps("sources")}
        >
          <ul className="space-y-2">
            {sources.map((source, i) => (
              <SourceItem
                key={i}
                source={source}
                citedIn={
                  source.content_id != null
                    ? (citingSections.get(source.content_id) ?? [])
                    : []
                }
                onGoToSection={goToSection}
              />
            ))}
          </ul>
        </DigestPart>
      )}
    </div>
  )
}

interface DigestPartProps {
  title: string
  count: number
  icon: React.ReactNode
  isOpen: boolean
  onOpenChange: (open: boolean) => void
  children: React.ReactNode
}

function DigestPart({
  title,
  count,
  icon,
  isOpen,
  onOpenChange,
  children,
}: DigestPartProps) {
  const partRef = React.useRef<HTMLDivElement>(null)

  const handleOpenChange = (open: boolean) => {
    flushSync(() => onOpenChange(open))
    // Collapsing from halfway down would otherwise land in a later part
    if (!open) partRef.current?.scrollIntoView({ block: "nearest" })
  }

  return (
    <Collapsible ref={partRef} open={isOpen} onOpenChange={handleOpenChange}>
      <CollapsibleTrigger className="bg-background focus-visible:ring-ring sticky top-0 z-10 flex w-full items-center gap-2 border-b py-3 text-left font-semibold focus-visible:ring-2 focus-visible:outline-none">
        <Chevron isOpen={isOpen} className="h-4 w-4" />
        {icon}
        {title} ({count})
      </CollapsibleTrigger>
      <CollapsibleContent className="space-y-3 pt-3">
        {children}
      </CollapsibleContent>
    </Collapsible>
  )
}

function Chevron({
  isOpen,
  className,
}: {
  isOpen: boolean
  className: string
}) {
  const Icon = isOpen ? ChevronDown : ChevronRight
  return <Icon className={cn("text-muted-foreground shrink-0", className)} />
}

interface SectionCardProps {
  id: string
  section: DigestSection
  knownIds: ReadonlySet<number>
}

function SectionCard({ id, section, knownIds }: SectionCardProps) {
  return (
    <article
      id={id}
      // Reached from the source list; the margin clears the sticky heading
      tabIndex={-1}
      className="focus:ring-ring scroll-mt-14 rounded-lg border p-4 outline-none focus:ring-2"
    >
      <h3 className="mb-1 font-medium">{section.title}</h3>
      <p className="mb-3 leading-relaxed">
        <CitedText text={section.summary} knownIds={knownIds} />
      </p>
      {section.details?.length > 0 && (
        <ul className="list-outside list-disc space-y-1.5 pl-5 text-sm leading-relaxed">
          {section.details.map((detail, i) => (
            <li key={i}>
              <CitedText text={detail} knownIds={knownIds} />
            </li>
          ))}
        </ul>
      )}
      {section.themes?.length > 0 && (
        <div className="mt-3 flex flex-wrap gap-1">
          {section.themes.map((theme, i) => (
            <Badge key={i} variant="outline">
              {theme}
            </Badge>
          ))}
        </div>
      )}
      {(section.followup_prompts?.length ?? 0) > 0 && (
        <FollowUpPrompts prompts={section.followup_prompts!} />
      )}
    </article>
  )
}

interface RoleRecommendationsProps {
  role: string
  items: string[]
  knownIds: ReadonlySet<number>
}

function RoleRecommendations({
  role,
  items,
  knownIds,
}: RoleRecommendationsProps) {
  const [isOpen, setIsOpen] = React.useState(true)

  return (
    <Collapsible
      open={isOpen}
      onOpenChange={setIsOpen}
      className="rounded-lg border"
    >
      <CollapsibleTrigger className="focus-visible:ring-ring flex w-full items-center gap-2 rounded-lg p-4 text-left font-medium capitalize focus-visible:ring-2 focus-visible:outline-none">
        <Chevron isOpen={isOpen} className="h-4 w-4" />
        {role.replace(/_/g, " ")} ({items.length})
      </CollapsibleTrigger>
      <CollapsibleContent>
        <ul className="list-outside list-disc space-y-1.5 pr-4 pb-4 pl-10 text-sm leading-relaxed">
          {items.map((item, i) => (
            <li key={i}>
              <CitedText text={item} knownIds={knownIds} />
            </li>
          ))}
        </ul>
      </CollapsibleContent>
    </Collapsible>
  )
}

interface SourceItemProps {
  source: DigestSource
  citedIn: CitingSection[]
  onGoToSection: (section: CitingSection) => void
}

function SourceItem({ source, citedIn, onGoToSection }: SourceItemProps) {
  const contentId = source.content_id

  return (
    <li className="rounded border p-3 text-sm">
      {contentId != null ? (
        <>
          <span className="text-muted-foreground">[{contentId}]</span>{" "}
          <ArticleLink contentId={contentId} className="font-medium">
            {source.title}
          </ArticleLink>
        </>
      ) : (
        <span className="font-medium">{source.title}</span>
      )}
      {source.publication && (
        <span className="text-muted-foreground"> - {source.publication}</span>
      )}
      {source.date && (
        <span className="text-muted-foreground"> ({source.date})</span>
      )}
      {citedIn.length > 0 && (
        <div className="mt-1.5 flex flex-wrap items-baseline gap-x-3 gap-y-1 text-xs">
          <span className="text-muted-foreground">Cited in:</span>
          {citedIn.map((section) => (
            <button
              key={`${section.group}-${section.index}`}
              type="button"
              onClick={() => onGoToSection(section)}
              className="text-primary text-left underline underline-offset-2"
            >
              {section.groupLabel}: {section.title}
            </button>
          ))}
        </div>
      )}
    </li>
  )
}

/** Collapsible follow-up prompts with copy-to-clipboard */
function FollowUpPrompts({ prompts }: { prompts: string[] }) {
  const [isOpen, setIsOpen] = React.useState(false)

  return (
    <div className="mt-2">
      <Button
        variant="ghost"
        size="sm"
        className="text-muted-foreground hover:text-foreground h-auto gap-1.5 px-2 py-1 text-xs"
        onClick={() => setIsOpen(!isOpen)}
        aria-expanded={isOpen}
      >
        <MessageSquare className="h-3 w-3" />
        Follow-up prompts ({prompts.length})
        <Chevron isOpen={isOpen} className="h-3 w-3" />
      </Button>
      {isOpen && (
        <div className="mt-2 space-y-2">
          {prompts.map((prompt, i) => (
            <CopyablePrompt key={i} prompt={prompt} />
          ))}
        </div>
      )}
    </div>
  )
}

function CopyablePrompt({ prompt }: { prompt: string }) {
  const [copied, setCopied] = React.useState(false)

  const handleCopy = async () => {
    await navigator.clipboard.writeText(prompt)
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }

  return (
    <div className="bg-muted/30 relative rounded-md border p-2.5 pr-9 text-sm leading-relaxed">
      {prompt}
      <Button
        variant="ghost"
        size="sm"
        className="absolute top-1 right-1 h-6 w-6 p-0"
        onClick={handleCopy}
        title="Copy prompt"
      >
        {copied ? (
          <Check className="h-3 w-3 text-green-500" />
        ) : (
          <Copy className="h-3 w-3" />
        )}
      </Button>
    </div>
  )
}
