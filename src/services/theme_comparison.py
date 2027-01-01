"""Compare the models that could match articles to themes with the reader's answers.

The rule that picks the model was fixed before the reader answered anything; see
``openspec/changes/keep-a-managed-theme-list/design.md``.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import random
import statistics
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from src.config.models import MODEL_REGISTRY, ModelStep, Provider, get_model_config
from src.models.content import Content
from src.models.topic import HIDDEN_TOPIC_STATUSES, Topic
from src.services.article_types import latest_summaries
from src.services.llm_router import LLMRouter
from src.services.mail_labels import MailLabels
from src.services.settings_service import SettingsService
from src.services.theme_candidates import ThemeIndex, free_text_themes
from src.services.theme_judge import Theme, article_text, batches, fit_question, same_question
from src.services.theme_labels import ThemeLabelService, drawn, fully_judged
from src.storage.database import get_db

THRESHOLDS_KEY = "theme_matching.thresholds"
SIMILARITY = "similarity only"  # Uses no model
TEXT_MODEL = "claude-haiku-5-5"

MAX_WRONG = 0.10  # Share of the attached themes that don't fit
# Thresholds aim lower: set right at the limit, new articles would exceed it half the time.
AIM_WRONG = 0.05
MAX_MISSED = 0.10  # Share of the fitting themes that aren't even up for review
CLEAR_DIFFERENCE = 0.10  # Smaller differences can be chance with 100 pairs
FOLDS = 5
NEVER = 2.0  # A threshold nothing reaches

SAME_NAME = 0.5  # A model more sure than not that a name means the theme
SAME_NAME_SIMILARITY = 0.85  # What the knowledge base uses today

_PARALLEL_ARTICLES = 6  # For each model
_NEW_PROVIDERS = (Provider.TYPESAFE, Provider.CLOUDFLARE)


class ThemeComparisonError(RuntimeError):
    """There is nothing to compare yet."""


@dataclass(frozen=True)
class Pair:
    """The reader's yes or no to a theme of an article."""

    content_id: int
    question: str
    fits: bool
    weight: float  # How many candidates it stands for


@dataclass(frozen=True)
class NameLabel:
    """The theme the reader chose for a free-text name, or none."""

    questions: dict[str, int]  # Question to theme, for the themes near the name
    topic_id: int | None
    is_candidate: bool  # Whether the search found the theme for the article


@dataclass(frozen=True)
class Article:
    text: str
    questions: dict[str, str]


@dataclass
class Dataset:
    articles: list[Article]
    pairs: list[Pair]
    names: list[NameLabel]
    similarity: dict[str, float]
    # Of the articles the reader judged completely: whether the search found each fitting theme
    found: list[bool] = field(default_factory=list)
    # The questions about the fitting themes of an article, the most important first
    orders: list[list[str]] = field(default_factory=list)


@dataclass
class Answers:
    """What one model said about all articles."""

    probabilities: dict[str, float] = field(default_factory=dict)
    provider: Provider | None = None
    seconds: list[float] = field(default_factory=list)
    cost: float = 0.0
    failed_requests: int = 0
    unanswered: int = 0
    error: str | None = None


@dataclass(frozen=True)
class Thresholds:
    review: float  # From here on, the reader decides
    attach: float


async def compare_models(
    models: Sequence[str] | None = None, apply: bool = False, router: LLMRouter | None = None
) -> dict[str, Any]:
    """Ask every model the reader's questions, measure them and pick one.

    ``apply`` stores the thresholds and the picked model.
    """
    with get_db() as db:
        data = await load_dataset(db)
    models = list(models or [TEXT_MODEL, *(m for m, i in MODEL_REGISTRY.items() if i.decision_api)])
    router = router or LLMRouter(get_model_config())
    replies = await asyncio.gather(*(ask_model(router, model, data.articles) for model in models))

    reports = [measure(SIMILARITY, Answers(data.similarity), data)]
    skipped = {}
    for model, answers in zip(models, replies, strict=True):
        if answers.probabilities:
            reports.append(measure(model, answers, data))
        else:
            skipped[model] = answers.error or "no answers"
    pick, reason = choose(reports)

    if apply and pick:
        with get_db() as db:
            settings = SettingsService(db)
            settings.set(THRESHOLDS_KEY, json.dumps({r["model"]: r["thresholds"] for r in reports}))
            if pick != SIMILARITY:
                settings.set(f"model.{ModelStep.THEME_MATCHING.value}", pick)
            db.commit()
    nearby = [n for n in data.names if n.topic_id is not None]
    return {
        "articles": len(data.articles),
        "pairs": len(data.pairs),
        "fitting_pairs": sum(pair.fits for pair in data.pairs),
        "names": len(data.names),
        "names_with_theme": len(nearby),
        "search": {
            "near_the_name": _share(
                sum(n.topic_id in n.questions.values() for n in nearby), nearby
            ),
            "near_the_article": _share(sum(n.is_candidate for n in nearby), nearby),
        },
        "fitting_themes": len(data.found),
        "fitting_themes_found": _share(sum(data.found), data.found),
        "models": reports,
        "skipped": skipped,
        "pick": pick,
        "reason": reason,
        "applied": bool(apply and pick),
    }


async def load_dataset(db: Session) -> Dataset:
    """Turn the reader's answers into questions for the models.

    The models get all questions the daily run would ask about an article, not
    only the labelled ones, so their time and cost are realistic too.
    """
    labels = ThemeLabelService(db)
    rows = labels.questions()
    if not rows:
        raise ThemeComparisonError("Prepare and answer the questions under Theme Questions first")
    if still_open := sum(question.answer is None and drawn(question) for question, _ in rows):
        raise ThemeComparisonError(f"{still_open} questions under Theme Questions are still open")

    themes = {
        t.id: Theme(t.id, t.name, t.definition)
        for t in db.query(Topic).filter(
            Topic.on_theme_list.is_(True), Topic.status.not_in(HIDDEN_TOPIC_STATUSES)
        )
    }
    index = await ThemeIndex.build(db, include_proposed=False)
    mail_labels = MailLabels.load()
    data = Dataset([], [], [], {})
    ids = {question.content_id for question, _ in rows}
    for summary, content in latest_summaries(db).filter(Content.id.in_(ids)).all():
        mine = [question for question, _ in rows if question.content_id == content.id]
        asked_names = [question.name for question in mine if question.name]
        names = list(dict.fromkeys([*free_text_themes(summary), *asked_names]))
        found = await index.search(summary, names, mail_labels.areas(content.metadata_json))

        fit = {c.topic_id: c.similarity for c in found.candidates}
        complete = fully_judged(mine)
        if complete:
            data.found += [q.topic_id in fit for q in mine if q.topic_id and q.answer == "yes"]
        # A theme only the reader found is a miss of the search. No model gets to see it.
        judged = [
            q for q in mine if q.topic_id and q.similarity is not None and (complete or drawn(q))
        ]
        for question in judged:  # Keep it, even if the search finds other themes by now
            fit.setdefault(question.topic_id, question.similarity)
        questions = {}
        for topic_id, similarity in fit.items():
            key = f"{content.id}-{topic_id}"
            questions[key] = fit_question(themes[topic_id])
            data.similarity[key] = similarity
        near: dict[str, dict[str, int]] = {}
        for number, name in enumerate(names):
            near[name] = {}
            for candidate in found.by_name[name]:
                key = f"{content.id}-n{number}-{candidate.topic_id}"
                questions[key] = same_question(name, themes[candidate.topic_id])
                data.similarity[key] = candidate.similarity
                near[name][key] = candidate.topic_id
        data.articles.append(Article(article_text(content.title, summary), questions))

        for question in judged:
            if question.answer != "unsure":
                key = f"{content.id}-{question.topic_id}"
                # With all themes judged, none has to stand for others
                weight = 1 if complete else question.stands_for
                data.pairs.append(Pair(content.id, key, question.answer == "yes", weight))
        ordered = sorted((q for q in mine if q.position is not None), key=lambda q: q.position or 0)
        data.orders.append([f"{content.id}-{q.topic_id}" for q in ordered])
        for question in mine:
            if question.name and question.answer != "unsure":
                chosen = question.answer_topic_id
                is_candidate = any(c.topic_id == chosen for c in found.candidates)
                data.names.append(NameLabel(near[question.name], chosen, is_candidate))
    if not any(pair.fits for pair in data.pairs) or all(pair.fits for pair in data.pairs):
        raise ThemeComparisonError("The comparison needs themes that fit and themes that don't")
    return data


async def ask_model(router: LLMRouter, model: str, articles: Sequence[Article]) -> Answers:
    answers = Answers()
    slots = asyncio.Semaphore(_PARALLEL_ARTICLES)

    async def ask(article: Article) -> None:
        async with slots:
            started = time.monotonic()
            complete = True
            for questions in batches(article.questions):
                try:
                    # Some provider clients block while they wait, which would stop
                    # the other models. A thread of its own keeps them apart.
                    reply = await asyncio.to_thread(
                        lambda asked: asyncio.run(
                            router.decide(model, article.text, asked, allow_fallback=False)
                        ),
                        questions,
                    )
                except Exception as error:
                    complete = False
                    answers.failed_requests += 1
                    answers.unanswered += len(questions)
                    answers.error = f"{type(error).__name__}: {error}"[:300]
                    continue
                answers.probabilities.update(reply.probabilities)
                answers.provider = reply.provider
                answers.unanswered += len(reply.unanswered)
                answers.cost += reply.cost
            if complete:
                answers.seconds.append(time.monotonic() - started)

    await asyncio.gather(*(ask(article) for article in articles))
    return answers


def find_thresholds(pairs: Sequence[Pair], probabilities: dict[str, float]) -> Thresholds:
    """The widest thresholds that keep wrong and missed themes within their limits."""
    rated = [(probabilities[p.question], p) for p in pairs if p.question in probabilities]
    values = sorted({probability for probability, _ in rated})
    # Between two values, so that a new article just below still counts
    cuts = [(low + high) / 2 for low, high in zip([0.0, *values], values, strict=False)]

    attach = NEVER
    for cut in cuts:
        above = [pair for probability, pair in rated if probability >= cut]
        if _weight(p for p in above if not p.fits) <= AIM_WRONG * _weight(above):
            attach = cut
            break
    review = 0.0
    fitting = _weight(pair for _, pair in rated if pair.fits)
    for cut in cuts:
        missed = _weight(pair for probability, pair in rated if pair.fits and probability < cut)
        if cut <= attach and missed <= MAX_MISSED * fitting:
            review = cut
    return Thresholds(review, attach)


def measure(model: str, answers: Answers, data: Dataset) -> dict[str, Any]:
    """Judge a model on articles that didn't take part in setting its thresholds."""
    articles = sorted({pair.content_id for pair in data.pairs})
    random.Random(0).shuffle(articles)  # noqa: S311 - splitting a sample, not a secret
    fold = {content_id: i % FOLDS for i, content_id in enumerate(articles)}
    attached = wrong = missed = review = 0.0
    for number in range(FOLDS):
        thresholds = find_thresholds(
            [p for p in data.pairs if fold[p.content_id] != number], answers.probabilities
        )
        for pair in data.pairs:
            if fold[pair.content_id] != number:
                continue
            probability = answers.probabilities.get(pair.question)
            if probability is not None and probability >= thresholds.attach:
                attached += pair.weight
                wrong += 0 if pair.fits else pair.weight
            elif probability is None or probability >= thresholds.review:
                review += pair.weight
            elif pair.fits:
                missed += pair.weight

    final = find_thresholds(data.pairs, answers.probabilities)
    total = _weight(data.pairs)
    fitting = _weight(pair for pair in data.pairs if pair.fits)
    return {
        "model": model,
        "provider": answers.provider.value if answers.provider else None,
        "wrong": wrong / attached if attached else None,  # Of the attached themes
        "missed": missed / fitting,  # Of the fitting themes
        "review": review / total,  # Of all pairs
        "loss": (missed + review) / total,
        "thresholds": {"review": round(final.review, 3), "attach": round(final.attach, 3)},
        **_name_results(model, answers, data.names),
        "calibration": _calibration(answers.probabilities, data.pairs),
        "order_right": _order_right(answers.probabilities, data.orders),
        "failed_requests": answers.failed_requests,
        "unanswered": answers.unanswered,
        "error": answers.error,
        "seconds_per_article": statistics.median(answers.seconds) if answers.seconds else None,
        "cost_per_article": answers.cost / len(data.articles),
    }


def choose(
    reports: Sequence[dict[str, Any]], rank: Callable[[dict[str, Any]], int] | None = None
) -> tuple[str | None, str]:
    """Apply the fixed rule. Of models about as good, the one with the lowest rank wins."""
    rank = rank or preference
    good = [r for r in reports if r["wrong"] is not None and r["wrong"] <= MAX_WRONG]
    if not good:
        return None, f"No candidate keeps wrong answers at or below {MAX_WRONG:.0%}."
    best = min(good, key=lambda r: r["loss"])
    close = [r for r in good if r["loss"] - best["loss"] < CLEAR_DIFFERENCE]
    pick = min(close, key=lambda r: (rank(r), r["loss"]))
    if len(close) == 1:
        return pick["model"], "It clearly has the fewest missed and review cases."
    others = ", ".join(r["model"] for r in close if r is not pick)
    return pick["model"], (
        f"The difference to {others} is too small to be sure, so the simpler choice wins."
    )


def preference(report: dict[str, Any]) -> int:
    """No model, then Haiku, then providers already in use, then new ones."""
    if report["model"] == SIMILARITY:
        return 0
    if report["model"] == TEXT_MODEL:
        return 1
    return 3 if report["provider"] in _NEW_PROVIDERS else 2


def _name_results(
    model: str, answers: Answers, names: Sequence[NameLabel]
) -> dict[str, float | None]:
    limit = SAME_NAME_SIMILARITY if model == SIMILARITY else SAME_NAME
    right: dict[bool, list[bool]] = {True: [], False: []}
    for name in names:
        rated = [
            (answers.probabilities[key], topic_id)
            for key, topic_id in name.questions.items()
            if key in answers.probabilities
        ]
        probability, topic_id = max(rated, default=(0.0, None))
        said = topic_id if probability >= limit else None
        # Without any answer, "none" would be right by accident.
        correct = said == name.topic_id and (bool(rated) or not name.questions)
        right[name.topic_id is not None].append(correct)
    return {
        "names_right": _share(sum(right[True]), right[True]),
        "none_right": _share(sum(right[False]), right[False]),
    }


def _calibration(
    probabilities: dict[str, float], pairs: Sequence[Pair]
) -> list[dict[str, float | int]]:
    """Of the pairs given about 80%, do about 80% fit?"""
    rows: list[dict[str, float | int]] = []
    for low, high in ((0.0, 0.3), (0.3, 0.7), (0.7, 1.01)):
        rated = [
            (probabilities[pair.question], pair.fits)
            for pair in pairs
            if low <= probabilities.get(pair.question, -1) < high
        ]
        if rated:
            rows.append(
                {
                    "pairs": len(rated),
                    "said": statistics.mean(probability for probability, _ in rated),
                    "fit": statistics.mean(fits for _, fits in rated),
                }
            )
    return rows


def _order_right(probabilities: dict[str, float], orders: Sequence[Sequence[str]]) -> float | None:
    """Of two fitting themes, how often does the more important one get the higher probability?

    Half would be chance. This shows whether a probability can serve as a weight; it
    doesn't take part in the choice of the model.
    """
    right = [
        probabilities[first] > probabilities[second]
        for order in orders
        for first, second in itertools.combinations(order, 2)
        if first in probabilities and second in probabilities
    ]
    return _share(sum(right), right)


def _weight(pairs: Any) -> float:
    return sum(pair.weight for pair in pairs)


def _share(count: int, of: Sequence[Any]) -> float | None:
    return count / len(of) if of else None


def report_lines(result: dict[str, Any]) -> list[str]:
    """The result as text for the terminal or the log."""

    def percent(value: float | None) -> str:
        return "-" if value is None else f"{value:.0%}"

    search = result["search"]
    lines = [
        f"{result['pairs']} pairs ({result['fitting_pairs']} fit) and {result['names']} names "
        f"from {result['articles']} articles. 'Not sure' answers are left out.",
        f"Candidate search: of {result['names_with_theme']} names with a theme, it was near the "
        f"name for {percent(search['near_the_name'])} and near the article for "
        f"{percent(search['near_the_article'])}.",
        f"In the articles you judged completely, it found "
        f"{percent(result['fitting_themes_found'])} of the {result['fitting_themes']} themes "
        "that fit.",
        "",
        f"{'':20}{'wrong':>7}{'missed':>8}{'review':>8}{'m+r':>6}{'names':>7}{'none':>6}"
        f"{'sec':>6}{'cents':>8}  thresholds",
    ]
    for r in result["models"]:
        seconds = "-" if r["seconds_per_article"] is None else f"{r['seconds_per_article']:.1f}"
        lines.append(
            f"{r['model']:20}{percent(r['wrong']):>7}{percent(r['missed']):>8}"
            f"{percent(r['review']):>8}{percent(r['loss']):>6}{percent(r['names_right']):>7}"
            f"{percent(r['none_right']):>6}{seconds:>6}{r['cost_per_article'] * 100:>8.4f}"
            f"  {r['thresholds']['review']} / {r['thresholds']['attach']}"
        )
    lines += [
        "",
        "wrong: attached themes that don't fit. missed: fitting themes that were dropped.",
        "review: pairs left to you. m+r: missed and review, as a share of all pairs.",
        "names, none: right theme for a name, and right 'none'. sec, cents: for each article.",
        "",
    ]
    for r in result["models"]:
        buckets = ", ".join(
            f"said {row['said']:.0%} - {row['fit']:.0%} fit ({row['pairs']})"
            for row in r["calibration"]
        )
        problems = (
            f"; {r['failed_requests']} failed requests, {r['unanswered']} questions unanswered"
            f" ({r['error'] or 'refused'})"
            if r["unanswered"]
            else ""
        )
        order = (
            f"; your order in {percent(r['order_right'])} of the cases"
            if r["order_right"] is not None
            else ""
        )
        lines.append(f"{r['model']}: {buckets}{order}{problems}")
    lines += [f"{model}: skipped, {error}" for model, error in result["skipped"].items()]
    lines += ["", f"Pick: {result['pick'] or 'none'}. {result['reason']}"]
    if result["applied"]:
        lines.append("Stored the thresholds and set the model for theme matching.")
    elif result["pick"]:
        lines.append("Nothing was changed. Run again with --apply to use it.")
    return lines
