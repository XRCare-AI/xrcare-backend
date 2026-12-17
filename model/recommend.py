""" Picks articles for a user from their survey answers, matching on each article's topics (categories and tags). """
import re
from datetime import date

from model.survey import WEIGHTS, INTERESTS   


def _selected(survey):
    """ Yields (question_id, option_id) for every saved answer """
    for question_id, answer in (survey or {}).items():
        for option_id in ([answer] if isinstance(answer, str) else answer or []):
            yield question_id, option_id


def _topic_text(article):
    """ Lowercase text of the article's category names/slugs and tags, to match keywords against """
    tags = article.get('tags') or []
    if isinstance(tags, str):
        tags = tags.split(',')
    parts = list(tags)
    for c in article.get('categories', []):
        parts += [c.get('name', ''), c.get('slug', '').replace('-', ' ')]
    return ' '.join(parts).lower()


def _hit(keyword, text):
    return re.search(r'\b' + re.escape(keyword), text) is not None


def recommend_articles(survey, articles, limit=3, exclude_slug=None):
    """ articles: the dicts from Article.read() (slug, categories [{name, slug}], tags, published ...).
    Returns the best matches as those same dicts, best first, newest first among equals. """
    picks = [(WEIGHTS.get(q, 1), INTERESTS.get(q, {}).get(o, [])) for q, o in _selected(survey)]
    today = date.today()
    ranked = []
    for article in articles:
        if article['slug'] == exclude_slug:
            continue
        text = _topic_text(article)
        # cap hits per answer so one article can't win on keyword stuffing
        score = sum(weight * min(sum(_hit(k, text) for k in keywords), 2) for weight, keywords in picks)
        published = date.fromisoformat(str(article['published'])[:10])
        score += max(0.0, 1 - (today - published).days / 365) * 0.5   # newer wins ties
        ranked.append((score, published, article))
    ranked.sort(key=lambda r: (r[0], r[1]), reverse=True)
    return [article for _, _, article in ranked[:limit]]
