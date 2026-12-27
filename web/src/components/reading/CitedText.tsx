/**
 * Digest text with working citations
 *
 * Turns "[160]" into a link to that article's summary and makes web
 * addresses clickable.
 */

import { ArticleLink } from "./ArticleLink"
import { splitCitedText } from "@/lib/citations"

interface CitedTextProps {
  text: string
  /** IDs of the digest's articles; other numbers stay plain text */
  knownIds: ReadonlySet<number>
}

export function CitedText({ text, knownIds }: CitedTextProps) {
  return splitCitedText(text, knownIds).map((part, i) => {
    switch (part.kind) {
      case "text":
        return part.text
      case "url":
        return (
          <a
            key={i}
            href={part.url}
            target="_blank"
            rel="noopener noreferrer"
            className="text-primary break-all underline underline-offset-2"
          >
            {part.url}
          </a>
        )
      case "citation":
        return (
          <ArticleLink
            key={i}
            contentId={part.contentId}
            label={`Source ${part.contentId}`}
          >
            [{part.contentId}]
          </ArticleLink>
        )
    }
  })
}
