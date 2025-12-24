import time
import os
from RetriveArticle import (
    create_db,
    update_last_execution_time,
    save_link_to_db
)

import json
from logger import log

class AutomaticNews:
    def __init__(self, username, password):
        self.username = username
        self.password = password
        create_db()

    """def fetch_and_process_articles(self):
        #sites =['https://www.hdblog.it/','https://www.smartworld.it/news', 'https://www.xataka.com/categoria/moviles', 'https://www.gsmarena.com/news.php3', 'https://www.theverge.com/tech', 'https://www.gossip.it/', 'https://www.isaechia.it/']
        #sites = ['https://shiftdelete.net/mobil','https://osxdaily.com/category/news/']
        sites = [""]
        for site in sites:
            links = SmartArticleExtractor.extract_links(site)
            for link in links:
                article_data = GenericArticleExtractor.extract_article(link['link'])
                if "error" not in article_data:
                    self.process_article(article_data)
                    save_link_to_db(link['link'])
        update_last_execution_time()"""

    def process_article(self, article_data):
        title = article_data.get("title")
        content = article_data.get("content") or article_data.get("text")
        image_url = article_data.get("image")
        categories = article_data.get("categories", [])

        if not content:
            log(f"Articolo '{title}' ignorato per mancanza di contenuto.")
            return

        # 🔄 Carica categorie da file

        try:
            with open("categories.json", "r", encoding="utf-8") as f:
                all_categories = json.load(f)
        except Exception as e:
            log(f"[Errore lettura categorie]: {e}")
            all_categories = []

        # 🔍 Recupera dettagli completi delle categorie selezionate
        used_categories = [cat for cat in all_categories if cat["name"] in categories]
        """"
        # ✅ Filtro semantico con descrizione
        from LangchainRewriter import filtra_link
        if filtra_link(content, used_categories) == 'no':
            log(f"⛔ Articolo skippato: le categorie non sono coerenti con il contenuto.")
            return"""

        # ✍🏻 Rielaborazione con LangChain
        from LangchainRewriter import rielabora_articolo
        rielaborated_content = rielabora_articolo(content)

        # 📛 Estrai nuovo titolo se presente
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(rielaborated_content, 'html.parser')
        h1_tag = soup.find('h1')
        if h1_tag:
            title = h1_tag.text.strip()
            h1_tag.extract()

        from BodyArticleParser import pulisci_testo_html_per_wordpress
        rielaborated_content = pulisci_testo_html_per_wordpress(str(soup).replace("&nbsp;", "").strip())

        # 👤 Selezione autore in base alla prima categoria usata
        selected_author = None
        for cat in used_categories:
            if cat.get("authors"):
                if len(cat["authors"]) == 1:
                    selected_author = cat["authors"][0]
                elif len(cat["authors"]) > 1:
                    import random
                    selected_author = random.choice(cat["authors"])
                break

        # 📤 Crea e pubblica articolo
        from PublishArticle import create_article, publish_article
        article_id = create_article(
            title=title,
            image_url=image_url,
            content=rielaborated_content,
            username=self.username,
            password=self.password,
            categories=categories,
            author_id=selected_author
        )

        import time
        time.sleep(1)

        publish_article(
            post_id=article_id,
            username=self.username,
            password=self.password
        )
        log(f"✍🏻 Articolo {title} pubblicato con successo.")


if __name__ == "__main__":
    manager = AutomaticNews(str(os.getenv("WP_USERNAME")), str(os.getenv("WP_PASSWORD")))
    manager.fetch_and_process_articles()
