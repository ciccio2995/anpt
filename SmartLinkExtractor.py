import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin, urlparse, urldefrag
import re


class SmartLinkExtractor:
    EXCLUDE_EXTENSIONS = (
        '.jpg', '.jpeg', '.png', '.gif', '.svg', '.webp',
        '.pdf', '.xml', '.json', '.ico', '.css', '.js', '.mp4', '.php3'
    )
    EXCLUDE_KEYWORDS = [
        'tag', 'category', 'contact', 'about', 'author', 'privacy', 'terms',
        'feed', 'search', 'newsletter', 'login', 'signup', 'register',
        'comment', 'team', 'tools', 'compare', 'glossary', 'faq', 'video',
        'review', 'shop', 'store', 'account', 'cart', 'checkout', 'social',
        'facebook', 'instagram', 'tiktok', 'twitter', 'youtube', 'newscomm'
    ]
    INCLUDE_HINTS = [
        'news', 'article', 'story', '2024', '2023', '2022', 'leak', 'launch',
        'update', 'reviewed', 'press', 'hands-on'
    ]

    @staticmethod
    def is_probable_article(href: str) -> bool:
        if not href or href.startswith('#') or '?' in href:
            return False
        href_lower = href.lower()
        if any(href_lower.endswith(ext) for ext in SmartLinkExtractor.EXCLUDE_EXTENSIONS):
            return False
        if any(x in href_lower for x in SmartLinkExtractor.EXCLUDE_KEYWORDS):
            return False

        return (
            any(h in href_lower for h in SmartLinkExtractor.INCLUDE_HINTS) or
            re.search(r'/\d{4}/\d{2}/\d{2}/', href_lower) or
            re.search(r'[a-z0-9_\-]{5,}-[a-z0-9_\-]{5,}', href_lower)
        )

    @staticmethod
    def extract_links(base_url):
        try:
            response = requests.get(base_url, timeout=10)
            response.raise_for_status()
        except Exception as e:
            print(f"Errore nel caricamento della pagina: {e}")
            return []

        soup = BeautifulSoup(response.text, 'html.parser')
        domain = urlparse(base_url).netloc
        seen = set()
        articles = []

        for tag in soup.find_all('a', href=True):
            href = tag['href'].strip()
            if not SmartLinkExtractor.is_probable_article(href):
                continue

            full_url = urljoin(base_url, urldefrag(href)[0])
            parsed = urlparse(full_url)
            normalized = parsed._replace(query="", fragment="").geturl().rstrip("/")

            if normalized in seen:
                continue
            if parsed.netloc and parsed.netloc != domain:
                continue

            seen.add(normalized)
            articles.append(normalized)

        return articles

if __name__ == "__main__":
    # ✅ puoi cambiare questo URL di test oppure chiedere input
    url = input("Inserisci l'URL da cui estrarre i link: ").strip()
    if not url:
        url = "https://www.gsmarena.com/news.php3"

    print(f"\n🔍 Estrazione link da: {url}\n")

    links = SmartLinkExtractor.extract_links(url)

    if not links:
        print("❌ Nessun link trovato.")
    else:
        print(f"✅ Trovati {len(links)} link validi:\n")
        for link in links:
            print("🔗", link)