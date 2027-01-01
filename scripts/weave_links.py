# /// script
# requires-python = ">=3.10"
# dependencies = ["weave-ai"]
#
# [tool.uv.sources]
# weave-ai = { git = "https://github.com/keltokhy/weave", rev = "f09d7b7c4aff28c39886f355828996753430cc98" }
# ///
"""Let Weave-8B answer the questions about links between articles.

Runs where the GPU is (24 GB or more), apart from the app, and sends nothing anywhere:

    uv run scripts/weave_links.py < pairs.json > weave.json

``aca kb export-links`` writes pairs.json, ``aca kb compare-link-models --weave weave.json``
reads the answers. The first run downloads the model (14 GB). Weave's license allows
only non-commercial use.
"""

from __future__ import annotations

import json
import sys
import time
from typing import Any

MODEL = "eltokh7/weave-8b-v0.1"

SAME_NEWS = (
    "Both articles report the same event, release or announcement. "
    "Being about the same subject is not enough."
)
BUILDS_ON = (
    "Article A continues the story of article B, answers it, or relies on what it says. "
    "Being about the same subject is not enough."
)
CONTRADICTS = "The main statements of article A support or contradict those of article B"


def answer(weave: Any, questions: dict[str, Any]) -> dict[str, Any]:
    """The probability of each kind of link for each pair."""
    articles = questions["articles"]
    started = time.perf_counter()
    # "exact" compares every pair, also if the articles don't fit into one pass
    how = {"on": "text", "id": "id", "strategy": "exact"}
    same = weave.same(articles, SAME_NEWS, **how)
    builds = weave.edge(articles, BUILDS_ON, **how)
    stance = weave.stance(articles, CONTRADICTS, **how)
    seconds = time.perf_counter() - started

    probabilities: dict[str, float | None] = {}
    for pair in questions["pairs"]:
        older, newer = pair["older"], pair["newer"]
        sides = stance.at(newer, older)
        probabilities[f"{pair['id']}-same_news"] = same.at(newer, older)
        probabilities[f"{pair['id']}-builds_on"] = builds.at(newer, older)
        probabilities[f"{pair['id']}-contradicts"] = sides and sides["p_oppose"]
    return {
        "model": MODEL.split("/")[1],
        "articles": len(articles),
        "seconds": seconds,
        "shortened": max(result.truncated for result in (same, builds, stance)),
        "probabilities": {key: p for key, p in probabilities.items() if p is not None},
    }


def main() -> None:
    questions = json.load(sys.stdin)
    import torch
    from weave import Weave

    if not (torch.cuda.is_available() or torch.backends.mps.is_available()):
        sys.exit("No GPU found. On a processor alone, Weave would take hours.")
    result = answer(Weave.from_pretrained(MODEL), questions)
    json.dump(result, sys.stdout)


if __name__ == "__main__":
    main()
