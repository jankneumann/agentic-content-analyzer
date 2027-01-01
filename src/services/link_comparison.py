"""Compare the models that could find links between articles with the reader's answers.

Most models read one pair at a time. Weave reads all articles at once, and runs outside
of the app: ``scripts/weave_links.py`` answers what ``weave_input`` exports.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy.orm import Session

from src.config.models import MODEL_REGISTRY, get_model_config
from src.models.article_link import LinkKind
from src.models.content import Content
from src.models.summary import Summary
from src.services.link_questions import LinkQuestionService, published_at
from src.services.llm_router import LLMRouter
from src.services.theme_comparison import (
    SIMILARITY,
    TEXT_MODEL,
    Answers,
    Article,
    Dataset,
    Pair,
    ThemeComparisonError,
    ask_model,
    choose,
    measure,
    preference,
)
from src.storage.database import get_db
from src.utils.summary_markdown import point_lines

QUESTIONS = {
    LinkKind.SAME_NEWS: (
        "Do both articles report the same event, release or announcement? "
        "Being about the same subject is not enough."
    ),
    LinkKind.BUILDS_ON: (
        "Does the newer article continue the story of the older one, answer it, or rely on "
        "what it says? Being about the same subject is not enough."
    ),
    LinkKind.CONTRADICTS: (
        "Do the main statements of the two articles contradict each other, so that both "
        "can't be right? A different emphasis is not enough."
    ),
}
MIN_LINKS = 10  # With fewer links of a kind, one answer would change the result too much


async def compare_link_models(
    models: Sequence[str] | None = None,
    weave: Mapping[str, Any] | None = None,
    router: LLMRouter | None = None,
) -> dict[str, Any]:
    """Ask every model about the reader's pairs and measure it for each kind of link."""
    with get_db() as db:
        articles, pairs, similarity = load_pairs(db)
    models = list(models or [TEXT_MODEL, *(m for m, i in MODEL_REGISTRY.items() if i.decision_api)])
    router = router or LLMRouter(get_model_config())
    replies = await asyncio.gather(*(ask_model(router, model, articles) for model in models))
    answered = dict(zip(models, replies, strict=True))

    weave_name = None
    if weave:
        weave_name = str(weave["model"])
        answered[weave_name] = _weave_answers(weave, articles)
    skipped = {m: a.error or "no answers" for m, a in answered.items() if not a.probabilities}

    def rank(report: dict[str, Any]) -> int:
        # Weave needs a GPU and a service of its own
        return 4 if report["model"] == weave_name else preference(report)

    kinds: dict[str, dict[str, Any]] = {}
    for kind, labels in pairs.items():
        links = sum(pair.fits for pair in labels)
        kinds[kind] = {"links": links, "models": [], "pick": None}
        if min(links, len(labels) - links) < MIN_LINKS:
            kinds[kind]["reason"] = (
                f"Too few pairs to compare the models; it takes {MIN_LINKS} with and without a link."
            )
            continue
        data = Dataset(articles, labels, [], {})
        reports = [measure(SIMILARITY, Answers(similarity), data)]
        reports += [measure(m, a, data) for m, a in answered.items() if m not in skipped]
        pick, reason = choose(reports, rank)
        kinds[kind] |= {"models": reports, "pick": pick, "reason": reason}
    return {
        "pairs": len(articles),
        "judged": len(pairs[LinkKind.SAME_NEWS]),
        "kinds": kinds,
        "weave": weave and {k: weave[k] for k in ("articles", "seconds", "shortened")},
        "skipped": skipped,
    }


def load_pairs(
    db: Session,
) -> tuple[list[Article], dict[LinkKind, list[Pair]], dict[str, float]]:
    """The questions about each pair, the reader's answers by kind, and the similarities."""
    rows = LinkQuestionService(db).pairs()
    if not rows:
        raise ThemeComparisonError("Prepare and answer the pairs under Link Questions first")
    if still_open := sum(question.answered_at is None for question, *_ in rows):
        raise ThemeComparisonError(f"{still_open} pairs under Link Questions are still open")
    articles = []
    labels: dict[LinkKind, list[Pair]] = {kind: [] for kind in LinkKind}
    similarity = {}
    for question, older, newer in rows:
        text = json.dumps(
            {"older_article": _article(*older), "newer_article": _article(*newer)},
            ensure_ascii=False,
        )
        keys = {kind: f"{question.id}-{kind}" for kind in LinkKind}
        articles.append(Article(text, {keys[kind]: QUESTIONS[kind] for kind in LinkKind}))
        similarity |= dict.fromkeys(keys.values(), question.similarity)
        if question.links is None:  # Not sure
            continue
        for kind, key in keys.items():
            fits = kind in question.links
            labels[kind].append(Pair(question.newer_id, key, fits, question.stands_for))
    return articles, labels, similarity


def weave_input(db: Session) -> dict[str, Any]:
    """What ``scripts/weave_links.py`` reads: the articles and the pairs, without answers."""
    rows = LinkQuestionService(db).pairs()
    if not rows:
        raise ThemeComparisonError("Prepare the pairs under Link Questions first")
    articles = {
        content.id: json.dumps(_article(summary, content), ensure_ascii=False)
        for _, older, newer in rows
        for summary, content in (older, newer)
    }
    return {
        "articles": [{"id": i, "text": text} for i, text in sorted(articles.items())],
        "pairs": [
            {"id": question.id, "older": question.older_id, "newer": question.newer_id}
            for question, *_ in rows
        ],
    }


def _article(summary: Summary, content: Content) -> dict[str, Any]:
    return {
        "title": content.title,
        "publication": content.publication,
        "published": published_at(content).date().isoformat(),
        "summary": summary.executive_summary,
        "points": point_lines(summary.points),
    }


def _weave_answers(weave: Mapping[str, Any], articles: Sequence[Article]) -> Answers:
    asked = {key for article in articles for key in article.questions}
    probabilities = {k: float(p) for k, p in weave["probabilities"].items() if k in asked}
    return Answers(
        probabilities,
        # Comparable with the others, which read one pair after another
        seconds=[weave["seconds"] / len(articles)],
        unanswered=len(asked) - len(probabilities),
        error="not in the file",
    )


_TITLES = {
    LinkKind.SAME_NEWS: "Same news",
    LinkKind.BUILDS_ON: "The newer builds on the older",
    LinkKind.CONTRADICTS: "They contradict each other",
}


def link_report_lines(result: Mapping[str, Any]) -> list[str]:
    """The result as text for the terminal."""

    def percent(value: float | None) -> str:
        return "-" if value is None else f"{value:.0%}"

    lines = [f"{result['judged']} of {result['pairs']} pairs. 'Not sure' answers are left out."]
    if weave := result["weave"]:
        lines.append(
            f"Weave compared {weave['articles']} articles in {weave['seconds']:.0f} seconds"
            + (f" and had to shorten {weave['shortened']} texts." if weave["shortened"] else ".")
        )
    for kind, found in result["kinds"].items():
        lines += ["", f"{_TITLES[kind]}: {found['links']} pairs"]
        if found["models"]:
            lines.append(
                f"{'':20}{'wrong':>7}{'missed':>8}{'review':>8}{'m+r':>6}{'sec':>7}{'cents':>8}"
            )
        for r in found["models"]:
            seconds = "-" if r["seconds_per_article"] is None else f"{r['seconds_per_article']:.2f}"
            unanswered = f"  {r['unanswered']} unanswered" if r["unanswered"] else ""
            lines.append(
                f"{r['model']:20}{percent(r['wrong']):>7}{percent(r['missed']):>8}"
                f"{percent(r['review']):>8}{percent(r['loss']):>6}{seconds:>7}"
                f"{r['cost_per_article'] * 100:>8.4f}{unanswered}"
            )
        lines.append(f"Pick: {found['pick'] or 'none'}. {found['reason']}")
    lines += [
        "",
        "wrong: links it would store that aren't any. missed: links it dropped.",
        "review: pairs left to you. m+r: missed and review, as a share of all pairs.",
        "sec, cents: for each pair, all kinds together.",
    ]
    lines += [f"{model}: skipped, {error}" for model, error in result["skipped"].items()]
    return lines
