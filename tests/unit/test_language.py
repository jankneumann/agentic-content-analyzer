"""Recognizing English."""

import pytest

from src.utils.language import is_english

OTHER = {
    "de": "Die neuen Modelle sind schneller und günstiger, aber der Einsatz in der Praxis ist nicht einfach. Viele Firmen prüfen, ob sich das für sie lohnt, und warten mit der Entscheidung auf das nächste Jahr. ",
    "fr": "Les nouveaux modèles sont plus rapides et moins chers, mais leur usage dans les entreprises est difficile. Beaucoup de sociétés étudient la question et attendent une décision pour la fin de l'année. ",
    "es": "Los nuevos modelos son más rápidos y baratos, pero el uso en las empresas no es sencillo. Muchas compañías estudian si vale la pena y esperan una decisión para el final del año. ",
    "pt": "Os novos modelos são mais rápidos e baratos, mas o uso nas empresas não é simples. Muitas companhias estudam se vale a pena e esperam uma decisão para o fim do ano. ",
    "it": "I nuovi modelli sono più veloci ed economici, ma il loro uso nelle aziende non è semplice. Molte società valutano la questione e aspettano una decisione per la fine dell'anno. ",
    "nl": "De nieuwe modellen zijn sneller en goedkoper, maar het gebruik in de praktijk is niet eenvoudig. Veel bedrijven kijken of het voor hen loont en wachten met een besluit tot het einde van het jaar. ",
    "sv": "De nya modellerna är snabbare och billigare, men det är svårt att använda dem i praktiken. Många företag undersöker om det lönar sig och väntar med ett beslut till slutet av året. ",
    "pl": "Nowe modele są szybsze i tańsze, ale ich wdrożenie w firmach nie jest proste. Wiele firm sprawdza, czy to się opłaca, i czeka z decyzją do końca roku, bo jest z tym dużo pracy. ",
    "ru": "Новые модели быстрее и дешевле, но их применение на практике остаётся сложным. Многие компании изучают, стоит ли это делать, и ждут конца года, чтобы принять решение. ",
    "zh": "新的模型更快也更便宜、但是在实际工作中使用它们并不容易。许多公司正在研究这样做是否值得、并等到年底再做决定。"
    * 3,
    "ja": "新しいモデルはより速く、より安くなりましたが、実際の仕事で使うのは簡単ではありません。多くの企業が検討を続けています。"
    * 3,
}
ENGLISH = "The new models are faster and cheaper, but using them in practice is not easy. Many companies are looking at whether it pays off and will decide by the end of the year. "


@pytest.mark.parametrize("language", OTHER)
def test_other_languages(language):
    links = "https://news.example/the/and/of/to?is=that "
    assert not is_english((OTHER[language] + links) * 3)


@pytest.mark.parametrize(
    "text",
    [
        ENGLISH * 3,
        "OpenAI launches GPT-6 | Google buys chip startup | Nvidia revenue jumps 40% | " * 10,
        ENGLISH * 3 + OTHER["de"],  # With a quote
        "Startup Le Chat du Nord raises funds; El Salvador and Las Vegas follow. " + ENGLISH * 2,
        "def f(x): return x\n" * 40,
        "",
        "Kurze Notiz",  # Too short to tell
    ],
)
def test_english_or_unclear(text):
    assert is_english(text)
