# core/news.py
"""News headline fetching via NewsAPI."""

try:
    import requests as _requests
    _requests_available = True
except ImportError:
    _requests_available = False
    _requests = None

from config import NEWS_API_KEY

_GENERAL_TOPICS = {"world", "general", "top", "latest", ""}


def _valid_headlines(articles: list[dict], count: int) -> list[str]:
    return [
        f"{i + 1}. {article['title']}"
        for i, article in enumerate(articles[:count])
        if article.get("title") and article["title"] != "[Removed]"
    ]


def get_news(topic: str = "technology", count: int = 3) -> str:
    """Fetch recent headlines using NewsAPI top-headlines."""
    if not _requests_available:
        return "The 'requests' package is not installed. Run: pip install requests"

    if not NEWS_API_KEY:
        return "News API key is not configured. Add NEWS_API_KEY to your .env file."

    if NEWS_API_KEY == "your_news_key":
        return "News API key is still set to the placeholder. Replace it with a real key in your .env file."

    url = "https://newsapi.org/v2/top-headlines"
    topic_clean = topic.strip() if topic else "world"

    if topic_clean.lower() in _GENERAL_TOPICS:
        params = {
            "category": "general",
            "pageSize": count,
            "apiKey": NEWS_API_KEY,
            "language": "en",
        }
        used_topic = "world"
    else:
        params = {
            "q": topic_clean,
            "pageSize": count,
            "apiKey": NEWS_API_KEY,
            "language": "en",
        }
        used_topic = topic_clean

    try:
        response = _requests.get(url, params=params, timeout=5)
        if response.status_code == 401:
            return "News API key is invalid. Check your NEWS_API_KEY in the .env file."
        if response.status_code == 426:
            return "This NewsAPI endpoint requires a paid plan. Use top headlines with a free-tier key."
        response.raise_for_status()
        data = response.json()
        articles = data.get("articles", [])
        headlines = _valid_headlines(articles, count)

        if not headlines and used_topic != "world":
            # Fallback for narrow topics/cities where top-headlines can be sparse.
            fallback_url = "https://newsapi.org/v2/everything"
            fallback_params = {
                "q": used_topic,
                "sortBy": "publishedAt",
                "pageSize": count,
                "apiKey": NEWS_API_KEY,
                "language": "en",
            }
            fallback_resp = _requests.get(fallback_url, params=fallback_params, timeout=5)
            # Only process response if it's not an auth/billing error
            if fallback_resp.status_code not in {401, 426}:
                try:
                    fallback_resp.raise_for_status()
                    fallback_data = fallback_resp.json()
                    fallback_articles = fallback_data.get("articles", [])
                    headlines = _valid_headlines(fallback_articles, count)
                except Exception:
                    pass

        if not headlines:
            return f"No news found for {used_topic}."

        return f"Here are the top {len(headlines)} headlines about {used_topic}: " + " | ".join(headlines)
    except _requests.exceptions.Timeout:
        return "News request timed out. Check your internet connection."
    except _requests.exceptions.RequestException as exc:
        return f"Could not fetch news: {exc}"
