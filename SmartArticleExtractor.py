import requests

try:
    from newspaper import Article  # type: ignore
except Exception:  # pragma: no cover
    Article = None


class SmartArticleExtractor:

    @staticmethod
    def extract_from_url(url: str) -> dict:
        if Article is None:
            return {"url": url, "error": "Dipendenza 'newspaper' non disponibile. Installa requirements.txt oppure abilita l'estrazione AI."}

        try:
            article = Article(url)
            article.download()
            article.parse()
        except Exception as e:
            return {"url": url, "error": str(e)}

        return {
            "url": url,
            "date": SmartArticleExtractor.parse_date(getattr(article, "publish_date", None)),
            "title": getattr(article, "title", None),
            "image": getattr(article, "top_image", None),
            "content": getattr(article, "text", None)
        }

    @staticmethod
    def parse_date(date_obj) -> str | None:
        if not date_obj:
            return None
        try:
            return date_obj.isoformat()
        except Exception:
            return None

    @staticmethod
    def extract_from_list(urls: list[str]) -> list[dict]:
        return [SmartArticleExtractor.extract_from_url(url) for url in urls]
