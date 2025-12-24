import os, zipfile, textwrap, json, shutil
from pathlib import Path

def write_file(base, rel, content):
    p = base/rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(textwrap.dedent(content).lstrip("\n"), encoding="utf-8")

# ---------- BACKEND ----------
backend = Path("/mnt/data/automaticnews_backend_full")
if backend.exists():
    shutil.rmtree(backend)
backend.mkdir(parents=True)

write_file(backend, "requirements.txt", """
Flask==3.0.3
Flask-Cors==5.0.0
Flask-JWT-Extended==4.6.0
Flask-SQLAlchemy==3.1.1
SQLAlchemy==2.0.36
python-dotenv==1.0.1
requests==2.32.3
python-dateutil==2.9.0.post0
cryptography==43.0.3
Werkzeug==3.0.6
beautifulsoup4==4.12.3
lxml==5.3.0

# AI Rewriter (optional but enabled if DEEPSEEK_API_KEY is set)
langchain==0.3.7
langchain-openai==0.2.6
pydantic==2.9.2
""")

write_file(backend, ".env.example", """
JWT_SECRET_KEY=change-me-super-secret
WP_SECRET_KEY=PASTE_FERNET_KEY_HERE
DATABASE_URL=sqlite:///automaticnews.db
CORS_ORIGINS=*
DEEPSEEK_API_KEY=
""")

write_file(backend, "config.py", """
import os
from dotenv import load_dotenv

load_dotenv()

class Config:
    SQLALCHEMY_DATABASE_URI = os.getenv("DATABASE_URL", "sqlite:///automaticnews.db")
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", "change-me-super-secret")
    WP_SECRET_KEY = os.getenv("WP_SECRET_KEY", "")
    CORS_ORIGINS = os.getenv("CORS_ORIGINS", "*")
    DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
    # DeepSeek base
    DEEPSEEK_API_BASE = os.getenv("DEEPSEEK_API_BASE", "https://api.deepseek.com/v1")
""")

write_file(backend, "db.py", """
from flask_sqlalchemy import SQLAlchemy
db = SQLAlchemy()
""")

write_file(backend, "security.py", """
from werkzeug.security import generate_password_hash, check_password_hash
from cryptography.fernet import Fernet

def hash_password(password: str) -> str:
    return generate_password_hash(password, method="pbkdf2:sha256", salt_length=16)

def verify_password(password: str, password_hash: str) -> bool:
    return check_password_hash(password_hash, password)

class WPCrypto:
    def __init__(self, secret_key: str):
        if not secret_key:
            raise ValueError("WP_SECRET_KEY mancante. Impostala nel file .env")
        self.fernet = Fernet(secret_key.encode("utf-8"))

    def encrypt(self, value: str) -> str:
        if value is None:
            return ""
        return self.fernet.encrypt(value.encode("utf-8")).decode("utf-8")

    def decrypt(self, value: str) -> str:
        if not value:
            return ""
        return self.fernet.decrypt(value.encode("utf-8")).decode("utf-8")
""")

write_file(backend, "models.py", """
from __future__ import annotations
from datetime import datetime
from db import db

category_authors = db.Table(
    "category_authors",
    db.Column("category_id", db.Integer, db.ForeignKey("wp_categories.id"), primary_key=True),
    db.Column("author_id", db.Integer, db.ForeignKey("wp_authors.id"), primary_key=True),
)

class User(db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    wordpress_sites = db.relationship("WordpressSite", back_populates="user", cascade="all, delete-orphan")

class WordpressSite(db.Model):
    __tablename__ = "wordpress_sites"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)

    domain = db.Column(db.String(255), nullable=False)
    wp_username = db.Column(db.String(255), nullable=False)
    wp_password_enc = db.Column(db.Text, nullable=False)

    prompt_link_filter = db.Column(db.Text, nullable=True)
    prompt_article_rewriter = db.Column(db.Text, nullable=True)

    enabled = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    user = db.relationship("User", back_populates="wordpress_sites")
    authors = db.relationship("WpAuthor", back_populates="wp_site", cascade="all, delete-orphan")
    categories = db.relationship("WpCategory", back_populates="wp_site", cascade="all, delete-orphan")
    scrape_sites = db.relationship("ScrapeSite", back_populates="wp_site", cascade="all, delete-orphan")
    visited_links = db.relationship("VisitedLink", back_populates="wp_site", cascade="all, delete-orphan")
    runs = db.relationship("PipelineRun", back_populates="wp_site", cascade="all, delete-orphan")

    __table_args__ = (db.UniqueConstraint("user_id", "domain", name="uq_user_domain"),)

class WpAuthor(db.Model):
    __tablename__ = "wp_authors"
    id = db.Column(db.Integer, primary_key=True)
    wp_site_id = db.Column(db.Integer, db.ForeignKey("wordpress_sites.id"), nullable=False, index=True)

    wp_author_id = db.Column(db.Integer, nullable=False)
    name = db.Column(db.String(255), nullable=False)
    slug = db.Column(db.String(255), nullable=True)

    wp_site = db.relationship("WordpressSite", back_populates="authors")

class WpCategory(db.Model):
    __tablename__ = "wp_categories"
    id = db.Column(db.Integer, primary_key=True)
    wp_site_id = db.Column(db.Integer, db.ForeignKey("wordpress_sites.id"), nullable=False, index=True)

    wp_category_id = db.Column(db.Integer, nullable=False)
    name = db.Column(db.String(255), nullable=False)
    slug = db.Column(db.String(255), nullable=True)
    color = db.Column(db.String(16), nullable=False, default="#999999")
    # NEW: description to be injected in prompts
    description = db.Column(db.Text, nullable=True)

    wp_site = db.relationship("WordpressSite", back_populates="categories")
    selectable_authors = db.relationship("WpAuthor", secondary=category_authors, lazy="select")

class ScrapeSite(db.Model):
    __tablename__ = "scrape_sites"
    id = db.Column(db.Integer, primary_key=True)
    wp_site_id = db.Column(db.Integer, db.ForeignKey("wordpress_sites.id"), nullable=False, index=True)

    source_url = db.Column(db.Text, nullable=False)
    target_category_id = db.Column(db.Integer, db.ForeignKey("wp_categories.id"), nullable=False)

    enabled = db.Column(db.Boolean, default=True, nullable=False)
    skip = db.Column(db.Boolean, default=False, nullable=False)
    ignore_date = db.Column(db.Boolean, default=False, nullable=False)

    wp_site = db.relationship("WordpressSite", back_populates="scrape_sites")
    target_category = db.relationship("WpCategory")

class VisitedLink(db.Model):
    __tablename__ = "visited_links"
    id = db.Column(db.Integer, primary_key=True)
    wp_site_id = db.Column(db.Integer, db.ForeignKey("wordpress_sites.id"), nullable=False, index=True)
    link = db.Column(db.Text, nullable=False)
    first_seen_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    wp_site = db.relationship("WordpressSite", back_populates="visited_links")
    __table_args__ = (db.UniqueConstraint("wp_site_id", "link", name="uq_site_link"),)

class PipelineRun(db.Model):
    __tablename__ = "pipeline_runs"
    id = db.Column(db.Integer, primary_key=True)
    wp_site_id = db.Column(db.Integer, db.ForeignKey("wordpress_sites.id"), nullable=False, index=True)

    mode = db.Column(db.String(16), nullable=False, default="dryrun")  # dryrun|draft|publish
    status = db.Column(db.String(16), nullable=False, default="running")  # running|done|error
    started_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    finished_at = db.Column(db.DateTime, nullable=True)

    stats_total_links = db.Column(db.Integer, default=0, nullable=False)
    stats_processed = db.Column(db.Integer, default=0, nullable=False)
    stats_published = db.Column(db.Integer, default=0, nullable=False)
    stats_errors = db.Column(db.Integer, default=0, nullable=False)

    error_message = db.Column(db.Text, nullable=True)

    wp_site = db.relationship("WordpressSite", back_populates="runs")
    articles = db.relationship("ArticleItem", back_populates="run", cascade="all, delete-orphan")

class ArticleItem(db.Model):
    __tablename__ = "articles"
    id = db.Column(db.Integer, primary_key=True)
    run_id = db.Column(db.Integer, db.ForeignKey("pipeline_runs.id"), nullable=False, index=True)
    wp_site_id = db.Column(db.Integer, db.ForeignKey("wordpress_sites.id"), nullable=False, index=True)

    scrape_site_id = db.Column(db.Integer, db.ForeignKey("scrape_sites.id"), nullable=True)
    source_list_url = db.Column(db.Text, nullable=True)
    source_article_url = db.Column(db.Text, nullable=False)

    extracted_title = db.Column(db.Text, nullable=True)
    extracted_image = db.Column(db.Text, nullable=True)
    extracted_text = db.Column(db.Text, nullable=True)

    rewritten_html = db.Column(db.Text, nullable=True)

    target_category_id = db.Column(db.Integer, db.ForeignKey("wp_categories.id"), nullable=True)
    wp_post_id = db.Column(db.Integer, nullable=True)
    wp_post_status = db.Column(db.String(16), nullable=True)  # draft|publish

    status = db.Column(db.String(16), nullable=False, default="scraped")  # scraped|rewritten|drafted|published|skipped|error
    error_message = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    run = db.relationship("PipelineRun", back_populates="articles")
""")

write_file(backend, "logger.py", """
import os
from datetime import datetime
from typing import List

class Logger:
    _logs: List[str] = []
    _max_logs = 2000

    @classmethod
    def _add(cls, level: str, message: str):
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        entry = f"[{ts}] [{level}] {message}"
        cls._logs.append(entry)
        if len(cls._logs) > cls._max_logs:
            cls._logs.pop(0)
        with open("app.log", "a", encoding="utf-8") as f:
            f.write(entry + "\\n")

    @classmethod
    def info(cls, m: str): cls._add("INFO", m)
    @classmethod
    def warning(cls, m: str): cls._add("WARNING", m)
    @classmethod
    def error(cls, m: str): cls._add("ERROR", m)
    @classmethod
    def debug(cls, m: str): cls._add("DEBUG", m)
    @classmethod
    def success(cls, m: str): cls._add("SUCCESS", m)

    @classmethod
    def get_logs(cls, level: str | None = None) -> List[str]:
        if level:
            return [x for x in cls._logs if f"[{level.upper()}]" in x]
        return cls._logs
""")

write_file(backend, "wp_client.py", """
import requests
from requests.auth import HTTPBasicAuth

class WPClient:
    def __init__(self, base_domain: str, username: str, password: str):
        self.base = base_domain.rstrip("/")
        self.session = requests.Session()
        self.session.auth = HTTPBasicAuth(username, password)
        self.session.headers.update({
            "User-Agent": "AutomaticNewsBot/1.0",
            "Accept": "application/json",
            "Content-Type": "application/json",
        })

    def get(self, path: str, params=None):
        url = f"{self.base}{path}"
        r = self.session.get(url, params=params or {}, allow_redirects=True, timeout=30)
        r.raise_for_status()
        return r.json()

    def post_json(self, path: str, payload: dict):
        url = f"{self.base}{path}"
        r = self.session.post(url, json=payload, allow_redirects=True, timeout=60)
        r.raise_for_status()
        return r.json()

    def upload_media(self, image_url: str):
        if not image_url:
            return None
        img = self.session.get(image_url, timeout=30)
        img.raise_for_status()
        ct = img.headers.get("Content-Type", "image/jpeg")
        headers = {
            "Content-Disposition": "attachment; filename=image.jpg",
            "Content-Type": ct
        }
        r = self.session.post(f"{self.base}/wp-json/wp/v2/media", data=img.content, headers=headers, timeout=60)
        r.raise_for_status()
        return r.json().get("id")

    def create_post(self, title: str, content_html: str, status: str, featured_media_id=None, category_wp_ids=None, author_wp_id=None):
        payload = {"title": title, "content": content_html, "status": status}
        if featured_media_id:
            payload["featured_media"] = featured_media_id
        if category_wp_ids:
            payload["categories"] = category_wp_ids
        if author_wp_id:
            payload["author"] = author_wp_id
        return self.post_json("/wp-json/wp/v2/posts", payload)

    def update_post_status(self, post_id: int, status: str):
        return self.post_json(f"/wp-json/wp/v2/posts/{post_id}", {"status": status})
""")

write_file(backend, "extractors.py", """
from __future__ import annotations
import re
import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin, urldefrag, urlparse

UA = "AutomaticNewsBot/1.0"

class LinkExtractor:
    EXCLUDE_EXTENSIONS = (
        '.jpg', '.jpeg', '.png', '.gif', '.svg', '.webp',
        '.pdf', '.xml', '.json', '.ico', '.css', '.js', '.mp4'
    )
    EXCLUDE_KEYWORDS = [
        'tag', 'category', 'contact', 'about', 'author', 'privacy', 'terms',
        'feed', 'search', 'newsletter', 'login', 'signup', 'register',
        'comment', 'team', 'tools', 'compare', 'glossary', 'faq', 'video',
        'shop', 'store', 'account', 'cart', 'checkout', 'social',
        'facebook', 'instagram', 'tiktok', 'twitter', 'youtube'
    ]
    INCLUDE_HINTS = [
        'news', 'article', 'story', 'leak', 'launch', 'update', 'hands-on',
        'review', 'press', 'rumor'
    ]

    @staticmethod
    def is_probable_article(href: str) -> bool:
        if not href or href.startswith('#'):
            return False
        href_lower = href.lower()
        if any(href_lower.endswith(ext) for ext in LinkExtractor.EXCLUDE_EXTENSIONS):
            return False
        if any(k in href_lower for k in LinkExtractor.EXCLUDE_KEYWORDS):
            return False
        return (
            any(h in href_lower for h in LinkExtractor.INCLUDE_HINTS) or
            re.search(r'/\\d{4}/\\d{2}/\\d{2}/', href_lower) or
            re.search(r'[a-z0-9_\\-]{5,}-[a-z0-9_\\-]{5,}', href_lower)
        )

    @staticmethod
    def extract_links(list_url: str) -> list[str]:
        r = requests.get(list_url, headers={"User-Agent": UA}, timeout=20)
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "html.parser")
        domain = urlparse(list_url).netloc
        seen = set()
        out = []
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            if not LinkExtractor.is_probable_article(href):
                continue
            full = urljoin(list_url, urldefrag(href)[0])
            parsed = urlparse(full)
            if parsed.netloc and parsed.netloc != domain:
                continue
            norm = parsed._replace(query="", fragment="").geturl().rstrip("/")
            if norm in seen:
                continue
            seen.add(norm)
            out.append(norm)
        return out

class ArticleExtractor:
    @staticmethod
    def extract(url: str) -> dict:
        r = requests.get(url, headers={"User-Agent": UA, "Accept": "text/html"}, timeout=30)
        r.raise_for_status()
        html = r.text
        soup = BeautifulSoup(html, "html.parser")

        # title
        title = None
        ogt = soup.find("meta", attrs={"property":"og:title"})
        if ogt and ogt.get("content"):
            title = ogt["content"].strip()
        if not title and soup.title and soup.title.text:
            title = soup.title.text.strip()
        if not title:
            h1 = soup.find("h1")
            if h1 and h1.get_text(strip=True):
                title = h1.get_text(strip=True)

        # image
        image = None
        ogi = soup.find("meta", attrs={"property":"og:image"})
        if ogi and ogi.get("content"):
            image = ogi["content"].strip()

        # text - prefer <article>
        text_parts = []
        article = soup.find("article")
        container = article if article else soup.body
        if container:
            for p in container.find_all(["p","h2","h3","li"], limit=200):
                t = p.get_text(" ", strip=True)
                if t and len(t) > 40:
                    text_parts.append(t)
        text = "\\n\\n".join(text_parts).strip() if text_parts else None

        return {"title": title, "image": image, "text": text}
""")

write_file(backend, "rewriter.py", """
from __future__ import annotations
import os
from typing import Optional
from logger import Logger

def rewrite_html(content: str, site_prompt: str, category_name: str, category_description: str | None, deepseek_api_key: str, deepseek_api_base: str) -> str:
    \"""
    Rewriter via DeepSeek (LangChain). If DEEPSEEK_API_KEY not set, returns a basic HTML.
    \"""
    if not content:
        return "<p>(contenuto vuoto)</p>"

    if not deepseek_api_key:
        Logger.warning("DEEPSEEK_API_KEY non impostata: salto rewriting e genero HTML base.")
        return "<p>" + "</p><p>".join([line.strip() for line in content.splitlines() if line.strip()][:80]) + "</p>"

    try:
        from langchain_openai import ChatOpenAI
        from langchain.prompts import PromptTemplate
    except Exception as e:
        Logger.error(f"LangChain non disponibile: {e}. Uso HTML base.")
        return "<p>" + "</p><p>".join([line.strip() for line in content.splitlines() if line.strip()][:80]) + "</p>"

    base_prompt = site_prompt or ""
    cat_desc = (category_description or "").strip()

    template = f\"\"\"{base_prompt}

Categoria target: "{{category_name}}"
Descrizione categoria (da includere nel contesto): "{{category_description}}"

### Input:
{{content}}

### Output:
Restituisci esclusivamente HTML pronto per WordPress. Nessuna spiegazione, nessuna nota.
\"\"\"

    llm = ChatOpenAI(
        temperature=0.7,
        model_name="deepseek-chat",
        openai_api_key=deepseek_api_key,
        openai_api_base=deepseek_api_base
    )
    prompt = PromptTemplate(input_variables=["content","category_name","category_description"], template=template)
    chain = prompt | llm
    res = chain.invoke({"content": content, "category_name": category_name, "category_description": cat_desc})
    html = getattr(res, "content", None) or str(res)
    return html.strip()
""")

write_file(backend, "pipeline.py", """
from __future__ import annotations
from datetime import datetime
from sqlalchemy import select

from db import db
from models import WordpressSite, ScrapeSite, VisitedLink, PipelineRun, ArticleItem, WpCategory
from logger import Logger
from extractors import LinkExtractor, ArticleExtractor
from security import WPCrypto
from wp_client import WPClient
from rewriter import rewrite_html

def run_pipeline(wp_site_id: int, user_id: int, mode: str = "dryrun", max_articles: int = 5, scrape_site_ids: list[int] | None = None) -> int:
    \"""
    mode: dryrun|draft|publish
    Returns run_id.
    \"""
    site: WordpressSite | None = db.session.get(WordpressSite, wp_site_id)
    if not site or site.user_id != user_id:
        raise ValueError("Site non trovato o non autorizzato")

    run = PipelineRun(wp_site_id=site.id, mode=mode, status="running")
    db.session.add(run)
    db.session.commit()

    try:
        Logger.info(f"RUN {run.id}: avvio pipeline per {site.domain} mode={mode}")

        # prepare WP client only if needed
        wp = None
        if mode in ("draft", "publish"):
            crypto = WPCrypto(_get_wp_secret())
            wp_pass = crypto.decrypt(site.wp_password_enc)
            wp = WPClient(site.domain, site.wp_username, wp_pass)

        q = select(ScrapeSite).where(ScrapeSite.wp_site_id == site.id, ScrapeSite.enabled == True)
        if scrape_site_ids:
            q = q.where(ScrapeSite.id.in_(scrape_site_ids))
        scrape_sites = db.session.execute(q).scalars().all()

        processed = 0
        published = 0
        errors = 0
        total_links = 0

        for ss in scrape_sites:
            if ss.skip:
                Logger.debug(f"RUN {run.id}: skip source {ss.source_url}")
                continue

            Logger.info(f"RUN {run.id}: estrazione link da {ss.source_url}")
            try:
                links = LinkExtractor.extract_links(ss.source_url)
            except Exception as e:
                errors += 1
                Logger.error(f"RUN {run.id}: errore link extractor {ss.source_url}: {e}")
                continue

            total_links += len(links)
            Logger.info(f"RUN {run.id}: trovati {len(links)} link")

            for link in links:
                if processed >= max_articles:
                    break

                if _is_visited(site.id, link):
                    continue

                item = ArticleItem(
                    run_id=run.id,
                    wp_site_id=site.id,
                    scrape_site_id=ss.id,
                    source_list_url=ss.source_url,
                    source_article_url=link,
                    target_category_id=ss.target_category_id,
                    status="scraped"
                )
                db.session.add(item)
                db.session.commit()

                try:
                    Logger.info(f"RUN {run.id}: estrazione articolo {link}")
                    art = ArticleExtractor.extract(link)
                    item.extracted_title = art.get("title")
                    item.extracted_image = art.get("image")
                    item.extracted_text = art.get("text")

                    # rewrite
                    cat = db.session.get(WpCategory, ss.target_category_id)
                    rewritten = rewrite_html(
                        content=item.extracted_text or "",
                        site_prompt=site.prompt_article_rewriter or "",
                        category_name=(cat.name if cat else "Categoria"),
                        category_description=(cat.description if cat else ""),
                        deepseek_api_key=_get_deepseek_key(),
                        deepseek_api_base=_get_deepseek_base(),
                    )
                    item.rewritten_html = rewritten
                    item.status = "rewritten"
                    db.session.commit()

                    # publish to WP
                    if wp:
                        # upload image (optional)
                        featured_media_id = None
                        try:
                            if item.extracted_image:
                                featured_media_id = wp.upload_media(item.extracted_image)
                        except Exception as eimg:
                            Logger.warning(f"RUN {run.id}: upload immagine fallito: {eimg}")

                        # categories: WP requires WP IDs, we store internal DB id + wp_category_id
                        cat_wp_ids = []
                        if cat and cat.wp_category_id:
                            cat_wp_ids = [cat.wp_category_id]

                        title = item.extracted_title or "Senza titolo"
                        created = wp.create_post(
                            title=title,
                            content_html=rewritten,
                            status="draft" if mode == "draft" else "draft",
                            featured_media_id=featured_media_id,
                            category_wp_ids=cat_wp_ids
                        )
                        item.wp_post_id = created.get("id")
                        item.wp_post_status = created.get("status")
                        item.status = "drafted"
                        db.session.commit()

                        if mode == "publish" and item.wp_post_id:
                            updated = wp.update_post_status(item.wp_post_id, "publish")
                            item.wp_post_status = updated.get("status")
                            item.status = "published"
                            db.session.commit()
                            published += 1

                    _mark_visited(site.id, link)
                    processed += 1

                except Exception as e:
                    errors += 1
                    item.status = "error"
                    item.error_message = str(e)
                    db.session.commit()
                    Logger.error(f"RUN {run.id}: errore su {link}: {e}")

            if processed >= max_articles:
                break

        run.stats_total_links = total_links
        run.stats_processed = processed
        run.stats_published = published
        run.stats_errors = errors
        run.status = "done"
        run.finished_at = datetime.utcnow()
        db.session.commit()

        Logger.success(f"RUN {run.id}: completata. processed={processed} published={published} errors={errors}")
        return run.id

    except Exception as e:
        run.status = "error"
        run.error_message = str(e)
        run.finished_at = datetime.utcnow()
        db.session.commit()
        Logger.error(f"RUN {run.id}: errore fatale: {e}")
        return run.id

def _is_visited(wp_site_id: int, link: str) -> bool:
    return db.session.execute(
        select(VisitedLink.id).where(VisitedLink.wp_site_id == wp_site_id, VisitedLink.link == link)
    ).scalar_one_or_none() is not None

def _mark_visited(wp_site_id: int, link: str):
    if _is_visited(wp_site_id, link):
        return
    db.session.add(VisitedLink(wp_site_id=wp_site_id, link=link))
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()

def _get_wp_secret() -> str:
    from flask import current_app
    return current_app.config["WP_SECRET_KEY"]

def _get_deepseek_key() -> str:
    from flask import current_app
    return current_app.config.get("DEEPSEEK_API_KEY", "")

def _get_deepseek_base() -> str:
    from flask import current_app
    return current_app.config.get("DEEPSEEK_API_BASE", "https://api.deepseek.com/v1")
""")

write_file(backend, "api.py", """
from __future__ import annotations
from flask import Blueprint, request
from flask_jwt_extended import create_access_token, jwt_required, get_jwt_identity
from sqlalchemy import select
import sqlalchemy.exc

from db import db
from models import User, WordpressSite, WpAuthor, WpCategory, ScrapeSite, VisitedLink, PipelineRun, ArticleItem
from security import hash_password, verify_password, WPCrypto
from wp_client import WPClient
from logger import Logger
from pipeline import run_pipeline

api = Blueprint("api", __name__, url_prefix="/api")

def _crypto():
    from flask import current_app
    return WPCrypto(current_app.config["WP_SECRET_KEY"])

def _me() -> User:
    return db.session.get(User, int(get_jwt_identity()))

def _site_for_user(site_id: int) -> WordpressSite | None:
    s = db.session.get(WordpressSite, site_id)
    if not s:
        return None
    if s.user_id != int(get_jwt_identity()):
        return None
    return s

def _json_error(message: str, status: int = 400, details=None):
    out = {"ok": False, "error": message}
    if details is not None:
        out["details"] = details
    return out, status

# -------- AUTH --------
@api.post("/auth/register")
def register():
    data = request.get_json(force=True) or {}
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""
    if not email or not password:
        return _json_error("email e password sono obbligatori", 400)
    exists = db.session.execute(select(User).where(User.email == email)).scalar_one_or_none()
    if exists:
        return _json_error("utente già registrato", 409)
    u = User(email=email, password_hash=hash_password(password))
    db.session.add(u)
    db.session.commit()
    return {"ok": True, "id": u.id, "email": u.email}

@api.post("/auth/login")
def login():
    data = request.get_json(force=True) or {}
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""
    u = db.session.execute(select(User).where(User.email == email)).scalar_one_or_none()
    if not u or not verify_password(password, u.password_hash):
        return _json_error("credenziali non valide", 401)
    token = create_access_token(identity=str(u.id))
    return {"ok": True, "token": token, "user": {"id": u.id, "email": u.email}}

# -------- SITES --------
@api.get("/sites")
@jwt_required()
def list_sites():
    me = _me()
    sites = db.session.execute(select(WordpressSite).where(WordpressSite.user_id == me.id)).scalars().all()
    return {"ok": True, "sites": [serialize_site(s) for s in sites]}

@api.post("/sites")
@jwt_required()
def create_site():
    me = _me()
    data = request.get_json(force=True) or {}
    domain = (data.get("domain") or "").strip()
    wp_username = (data.get("wp_username") or "").strip()
    wp_password = data.get("wp_password") or ""
    if not domain or not wp_username or not wp_password:
        return _json_error("domain, wp_username, wp_password obbligatori", 400)
    c = _crypto()
    site = WordpressSite(
        user_id=me.id,
        domain=domain,
        wp_username=wp_username,
        wp_password_enc=c.encrypt(wp_password),
        prompt_link_filter=data.get("prompt_link_filter"),
        prompt_article_rewriter=data.get("prompt_article_rewriter"),
        enabled=bool(data.get("enabled", True)),
    )
    db.session.add(site)
    try:
        db.session.commit()
    except sqlalchemy.exc.IntegrityError:
        db.session.rollback()
        return _json_error("esiste già un sito con questo dominio per l'utente", 409)
    return {"ok": True, "site": serialize_site(site)}

@api.put("/sites/<int:site_id>")
@jwt_required()
def update_site(site_id: int):
    site = _site_for_user(site_id)
    if not site:
        return _json_error("site non trovato", 404)
    data = request.get_json(force=True) or {}
    if "domain" in data: site.domain = (data.get("domain") or "").strip()
    if "wp_username" in data: site.wp_username = (data.get("wp_username") or "").strip()
    if "wp_password" in data:
        site.wp_password_enc = _crypto().encrypt(data.get("wp_password") or "")
    if "enabled" in data: site.enabled = bool(data.get("enabled"))
    if "prompt_link_filter" in data: site.prompt_link_filter = data.get("prompt_link_filter")
    if "prompt_article_rewriter" in data: site.prompt_article_rewriter = data.get("prompt_article_rewriter")
    db.session.commit()
    return {"ok": True, "site": serialize_site(site)}

@api.delete("/sites/<int:site_id>")
@jwt_required()
def delete_site(site_id: int):
    site = _site_for_user(site_id)
    if not site:
        return _json_error("site non trovato", 404)
    db.session.delete(site)
    db.session.commit()
    return {"ok": True}

# -------- SYNC WP (authors/categories) --------
@api.post("/sites/<int:site_id>/sync")
@jwt_required()
def sync_site(site_id: int):
    site = _site_for_user(site_id)
    if not site:
        return _json_error("site non trovato", 404)

    wp_pass = _crypto().decrypt(site.wp_password_enc)
    wp = WPClient(site.domain, site.wp_username, wp_pass)

    try:
        wp_authors = wp.get("/wp-json/wp/v2/users", params={"per_page": 100})
        wp_categories = wp.get("/wp-json/wp/v2/categories", params={"per_page": 100})
    except Exception as e:
        return _json_error("sync fallita", 400, details=str(e))

    # upsert authors
    by_wp_id = {a.wp_author_id: a for a in site.authors}
    added_a = 0
    for a in wp_authors:
        wp_id = int(a.get("id"))
        name = a.get("name") or a.get("slug") or f"Author {wp_id}"
        slug = a.get("slug")
        if wp_id in by_wp_id:
            by_wp_id[wp_id].name = name
            by_wp_id[wp_id].slug = slug
        else:
            db.session.add(WpAuthor(wp_site_id=site.id, wp_author_id=wp_id, name=name, slug=slug))
            added_a += 1

    # upsert categories (preserve color/description if existing)
    by_wp_cat_id = {c.wp_category_id: c for c in site.categories}
    added_c = 0
    for c in wp_categories:
        wp_id = int(c.get("id"))
        name = c.get("name") or c.get("slug") or f"Category {wp_id}"
        slug = c.get("slug")
        if wp_id in by_wp_cat_id:
            by_wp_cat_id[wp_id].name = name
            by_wp_cat_id[wp_id].slug = slug
        else:
            db.session.add(WpCategory(wp_site_id=site.id, wp_category_id=wp_id, name=name, slug=slug, color="#999999", description=""))
            added_c += 1

    db.session.commit()
    return {"ok": True, "added": {"authors": added_a, "categories": added_c}, "totals": {"authors": len(site.authors), "categories": len(site.categories)}}

# -------- CATEGORIES --------
@api.get("/sites/<int:site_id>/categories")
@jwt_required()
def list_categories(site_id: int):
    site = _site_for_user(site_id)
    if not site:
        return _json_error("site non trovato", 404)
    return {"ok": True, "categories": [serialize_category(c) for c in site.categories]}

@api.put("/categories/<int:category_id>")
@jwt_required()
def update_category(category_id: int):
    cat = db.session.get(WpCategory, category_id)
    if not cat:
        return _json_error("categoria non trovata", 404)
    site = _site_for_user(cat.wp_site_id)
    if not site:
        return _json_error("non autorizzato", 403)
    data = request.get_json(force=True) or {}
    if "color" in data: cat.color = (data.get("color") or "#999999").strip()
    if "description" in data: cat.description = data.get("description") or ""
    db.session.commit()
    return {"ok": True, "category": serialize_category(cat)}

# -------- SCRAPE SITES --------
@api.get("/sites/<int:site_id>/scrape-sites")
@jwt_required()
def list_scrape_sites(site_id: int):
    site = _site_for_user(site_id)
    if not site:
        return _json_error("site non trovato", 404)
    return {"ok": True, "scrape_sites": [serialize_scrape(x) for x in site.scrape_sites]}

@api.post("/sites/<int:site_id>/scrape-sites")
@jwt_required()
def create_scrape_site(site_id: int):
    site = _site_for_user(site_id)
    if not site:
        return _json_error("site non trovato", 404)
    data = request.get_json(force=True) or {}
    source_url = (data.get("source_url") or "").strip()
    target_category_id = data.get("target_category_id")
    if not source_url or not target_category_id:
        return _json_error("source_url e target_category_id obbligatori", 400)
    cat = db.session.get(WpCategory, int(target_category_id))
    if not cat or cat.wp_site_id != site.id:
        return _json_error("categoria target non valida", 400)

    ss = ScrapeSite(
        wp_site_id=site.id,
        source_url=source_url,
        target_category_id=cat.id,
        enabled=bool(data.get("enabled", True)),
        skip=bool(data.get("skip", False)),
        ignore_date=bool(data.get("ignore_date", False)),
    )
    db.session.add(ss)
    db.session.commit()
    return {"ok": True, "scrape_site": serialize_scrape(ss)}

@api.put("/scrape-sites/<int:scrape_id>")
@jwt_required()
def update_scrape_site(scrape_id: int):
    ss = db.session.get(ScrapeSite, scrape_id)
    if not ss:
        return _json_error("scrape site non trovato", 404)
    site = _site_for_user(ss.wp_site_id)
    if not site:
        return _json_error("non autorizzato", 403)
    data = request.get_json(force=True) or {}
    if "source_url" in data: ss.source_url = (data.get("source_url") or "").strip()
    if "enabled" in data: ss.enabled = bool(data.get("enabled"))
    if "skip" in data: ss.skip = bool(data.get("skip"))
    if "ignore_date" in data: ss.ignore_date = bool(data.get("ignore_date"))
    if "target_category_id" in data:
        cat = db.session.get(WpCategory, int(data.get("target_category_id")))
        if not cat or cat.wp_site_id != site.id:
            return _json_error("categoria target non valida", 400)
        ss.target_category_id = cat.id
    db.session.commit()
    return {"ok": True, "scrape_site": serialize_scrape(ss)}

@api.delete("/scrape-sites/<int:scrape_id>")
@jwt_required()
def delete_scrape_site(scrape_id: int):
    ss = db.session.get(ScrapeSite, scrape_id)
    if not ss:
        return _json_error("scrape site non trovato", 404)
    site = _site_for_user(ss.wp_site_id)
    if not site:
        return _json_error("non autorizzato", 403)
    db.session.delete(ss)
    db.session.commit()
    return {"ok": True}

# -------- PIPELINE RUN --------
@api.post("/sites/<int:site_id>/run")
@jwt_required()
def run_site(site_id: int):
    site = _site_for_user(site_id)
    if not site:
        return _json_error("site non trovato", 404)
    data = request.get_json(force=True) or {}
    mode = (data.get("mode") or "dryrun").strip()
    max_articles = int(data.get("max_articles") or 5)
    scrape_site_ids = data.get("scrape_site_ids")
    if scrape_site_ids is not None:
        scrape_site_ids = [int(x) for x in scrape_site_ids]
    run_id = run_pipeline(site.id, int(get_jwt_identity()), mode=mode, max_articles=max_articles, scrape_site_ids=scrape_site_ids)
    return {"ok": True, "run_id": run_id}

@api.get("/sites/<int:site_id>/runs")
@jwt_required()
def list_runs(site_id: int):
    site = _site_for_user(site_id)
    if not site:
        return _json_error("site non trovato", 404)
    runs = db.session.execute(select(PipelineRun).where(PipelineRun.wp_site_id == site.id).order_by(PipelineRun.id.desc()).limit(50)).scalars().all()
    return {"ok": True, "runs": [serialize_run(r) for r in runs]}

@api.get("/runs/<int:run_id>")
@jwt_required()
def get_run(run_id: int):
    run = db.session.get(PipelineRun, run_id)
    if not run:
        return _json_error("run non trovato", 404)
    site = _site_for_user(run.wp_site_id)
    if not site:
        return _json_error("non autorizzato", 403)
    return {"ok": True, "run": serialize_run(run, include_articles=True)}

@api.get("/logs")
@jwt_required()
def get_logs():
    level = request.args.get("level")
    logs = Logger.get_logs(level)
    return {"ok": True, "logs": logs[-500:]}

# -------- SERIALIZERS --------
def serialize_site(s: WordpressSite):
    return {
        "id": s.id,
        "domain": s.domain,
        "wp_username": s.wp_username,
        "enabled": s.enabled,
        "prompt_link_filter": s.prompt_link_filter,
        "prompt_article_rewriter": s.prompt_article_rewriter,
        "counts": {
            "categories": len(s.categories),
            "scrape_sites": len(s.scrape_sites),
            "runs": len(s.runs),
        }
    }

def serialize_category(c: WpCategory):
    return {"id": c.id, "wp_category_id": c.wp_category_id, "name": c.name, "slug": c.slug, "color": c.color, "description": c.description}

def serialize_scrape(s: ScrapeSite):
    return {"id": s.id, "source_url": s.source_url, "target_category_id": s.target_category_id, "enabled": s.enabled, "skip": s.skip, "ignore_date": s.ignore_date}

def serialize_run(r: PipelineRun, include_articles: bool=False):
    out = {
        "id": r.id,
        "wp_site_id": r.wp_site_id,
        "mode": r.mode,
        "status": r.status,
        "started_at": r.started_at.isoformat() if r.started_at else None,
        "finished_at": r.finished_at.isoformat() if r.finished_at else None,
        "stats": {
            "total_links": r.stats_total_links,
            "processed": r.stats_processed,
            "published": r.stats_published,
            "errors": r.stats_errors,
        },
        "error_message": r.error_message,
    }
    if include_articles:
        out["articles"] = [serialize_article(a) for a in r.articles]
    return out

def serialize_article(a: ArticleItem):
    return {
        "id": a.id,
        "source_article_url": a.source_article_url,
        "source_list_url": a.source_list_url,
        "status": a.status,
        "extracted_title": a.extracted_title,
        "extracted_image": a.extracted_image,
        "target_category_id": a.target_category_id,
        "wp_post_id": a.wp_post_id,
        "wp_post_status": a.wp_post_status,
        "error_message": a.error_message,
        "created_at": a.created_at.isoformat() if a.created_at else None,
    }
""")

write_file(backend, "app.py", """
from flask import Flask
from flask_cors import CORS
from flask_jwt_extended import JWTManager
from config import Config
from db import db
from api import api

def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)

    CORS(app, resources={r"/api/*": {"origins": app.config["CORS_ORIGINS"]}})
    db.init_app(app)
    JWTManager(app)

    with app.app_context():
        db.create_all()

    app.register_blueprint(api)

    @app.get("/health")
    def health():
        return {"status": "ok"}

    return app

if __name__ == "__main__":
    app = create_app()
    app.run(debug=True)
""")

write_file(backend, "README.md", """
# AutomaticNews Backend (API only)

## Setup
1) Create venv + install:
   pip install -r requirements.txt

2) Create `.env` from `.env.example` and set:
   - WP_SECRET_KEY (Fernet key)
   - JWT_SECRET_KEY
   - DEEPSEEK_API_KEY (optional, to enable rewriting)

   Generate Fernet key:
   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

3) Run:
   python app.py

## Notes
- Pipeline endpoint: POST /api/sites/<site_id>/run { mode: dryrun|draft|publish, max_articles: 5 }
- Logs: GET /api/logs
""")

backend_zip = "/mnt/data/automaticnews_backend_only.zip"
with zipfile.ZipFile(backend_zip, "w", zipfile.ZIP_DEFLATED) as z:
    for root, dirs, files in os.walk(backend):
        for fn in files:
            full = Path(root)/fn
            z.write(full, arcname=str(full.relative_to(backend)))

# ---------- FRONTEND (Next.js) ----------
frontend = Path("/mnt/data/automaticnews_frontend")
if frontend.exists():
    shutil.rmtree(frontend)
frontend.mkdir(parents=True)

package = {
  "name": "automaticnews-frontend",
  "private": True,
  "version": "0.1.0",
  "scripts": {
    "dev": "next dev",
    "build": "next build",
    "start": "next start"
  },
  "dependencies": {
    "next": "14.2.15",
    "react": "18.3.1",
    "react-dom": "18.3.1"
  }
}
write_file(frontend, "package.json", json.dumps(package, indent=2))
write_file(frontend, "next.config.mjs", """
/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
};
export default nextConfig;
""")
write_file(frontend, ".env.local.example", """
NEXT_PUBLIC_API_BASE=http://127.0.0.1:5000
""")

write_file(frontend, "app/layout.tsx", """
export const metadata = {
  title: "AutomaticNews",
  description: "Dashboard",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="it">
      <body style={{ fontFamily: "system-ui, -apple-system, Segoe UI, Roboto, sans-serif", margin: 0 }}>
        <div style={{ maxWidth: 1100, margin: "0 auto", padding: 20 }}>
          {children}
        </div>
      </body>
    </html>
  );
}
""")

write_file(frontend, "app/page.tsx", """
import Link from "next/link";

export default function Home() {
  return (
    <div>
      <h1>AutomaticNews</h1>
      <p>Frontend di test (simula il sito finale).</p>
      <ul>
        <li><Link href="/login">Login</Link></li>
        <li><Link href="/dashboard">Dashboard</Link></li>
      </ul>
    </div>
  );
}
""")

write_file(frontend, "app/login/page.tsx", """
"use client";

import { useState } from "react";

const API = process.env.NEXT_PUBLIC_API_BASE || "http://127.0.0.1:5000";

export default function LoginPage() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [out, setOut] = useState<string>("");

  async function register() {
    setOut("");
    const res = await fetch(`${API}/api/auth/register`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password }),
    });
    const txt = await res.text();
    setOut(txt);
  }

  async function login() {
    setOut("");
    const res = await fetch(`${API}/api/auth/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password }),
    });
    const json = await res.json().catch(() => null);
    if (res.ok && json?.token) {
      localStorage.setItem("token", json.token);
      window.location.href = "/dashboard";
      return;
    }
    setOut(JSON.stringify(json ?? { error: "login failed" }, null, 2));
  }

  return (
    <div style={{ maxWidth: 520 }}>
      <h1>Login</h1>
      <p style={{ opacity: 0.8 }}>Imposta NEXT_PUBLIC_API_BASE in .env.local</p>

      <label>Email</label>
      <input value={email} onChange={(e) => setEmail(e.target.value)} style={inputStyle} />

      <label>Password</label>
      <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} style={inputStyle} />

      <div style={{ display: "flex", gap: 10, marginTop: 12 }}>
        <button onClick={login}>Login</button>
        <button onClick={register} style={{ opacity: 0.9 }}>Register</button>
      </div>

      <pre style={preStyle}>{out}</pre>
    </div>
  );
}

const inputStyle: React.CSSProperties = { width: "100%", padding: 10, borderRadius: 10, border: "1px solid rgba(128,128,128,.35)", marginTop: 6 };
const preStyle: React.CSSProperties = { background: "rgba(128,128,128,.12)", padding: 10, borderRadius: 10, overflow: "auto", marginTop: 14, maxHeight: 280 };
""")

write_file(frontend, "app/dashboard/page.tsx", """
"use client";

import { useEffect, useState } from "react";
import Link from "next/link";

const API = process.env.NEXT_PUBLIC_API_BASE || "http://127.0.0.1:5000";

type Site = { id:number; domain:string; wp_username:string; enabled:boolean; counts?:any };

export default function Dashboard() {
  const [sites, setSites] = useState<Site[]>([]);
  const [out, setOut] = useState<string>("");

  function token() {
    return typeof window !== "undefined" ? localStorage.getItem("token") : null;
  }

  async function apiFetch(path: string, options: RequestInit = {}) {
    const t = token();
    if (!t) { window.location.href = "/login"; return null; }
    const res = await fetch(`${API}${path}`, {
      ...options,
      headers: {
        ...(options.headers || {}),
        "Content-Type": "application/json",
        "Authorization": `Bearer ${t}`,
      },
    });
    const txt = await res.text();
    if (!res.ok) throw new Error(txt);
    return JSON.parse(txt);
  }

  async function loadSites() {
    const data = await apiFetch("/api/sites");
    if (data) setSites(data.sites || []);
  }

  useEffect(() => { loadSites().catch(e => setOut(String(e))); }, []);

  async function createSite(ev: any) {
    ev.preventDefault();
    const form = new FormData(ev.currentTarget);
    const payload = {
      domain: String(form.get("domain")||""),
      wp_username: String(form.get("wp_username")||""),
      wp_password: String(form.get("wp_password")||""),
      prompt_article_rewriter: String(form.get("prompt_article_rewriter")||""),
      prompt_link_filter: String(form.get("prompt_link_filter")||""),
    };
    const data = await apiFetch("/api/sites", { method: "POST", body: JSON.stringify(payload) });
    setOut(JSON.stringify(data, null, 2));
    await loadSites();
  }

  return (
    <div>
      <div style={{ display:"flex", justifyContent:"space-between", alignItems:"center", gap:10 }}>
        <h1>Dashboard</h1>
        <button onClick={() => { localStorage.removeItem("token"); window.location.href="/login"; }}>Logout</button>
      </div>

      <div style={card}>
        <h2>Crea WordPress Site</h2>
        <form onSubmit={createSite}>
          <label>Domain</label>
          <input name="domain" placeholder="https://www.phonetoday.it" style={input} />
          <label>WP Username</label>
          <input name="wp_username" placeholder="admin" style={input} />
          <label>WP Password / Application Password</label>
          <input name="wp_password" type="password" style={input} />
          <label>Prompt Rewriter (site)</label>
          <textarea name="prompt_article_rewriter" rows={3} style={input} />
          <label>Prompt Link Filter (site)</label>
          <textarea name="prompt_link_filter" rows={3} style={input} />
          <div style={{ marginTop: 10 }}>
            <button type="submit">Salva</button>
          </div>
        </form>
      </div>

      <div style={card}>
        <h2>Siti</h2>
        <ul>
          {sites.map(s => (
            <li key={s.id} style={{ marginBottom: 8 }}>
              <Link href={`/sites/${s.id}`}>{s.domain}</Link> <span style={{ opacity:0.7 }}>({s.wp_username})</span>
            </li>
          ))}
        </ul>
      </div>

      <div style={card}>
        <h2>Output</h2>
        <pre style={pre}>{out}</pre>
      </div>
    </div>
  );
}

const card: React.CSSProperties = { border:"1px solid rgba(128,128,128,.3)", borderRadius: 12, padding: 14, marginBottom: 16 };
const input: React.CSSProperties = { width:"100%", padding: 10, borderRadius: 10, border:"1px solid rgba(128,128,128,.35)", marginTop: 6 };
const pre: React.CSSProperties = { background:"rgba(128,128,128,.12)", padding: 10, borderRadius: 10, overflow:"auto", maxHeight: 320 };
""")

write_file(frontend, "app/sites/[id]/page.tsx", """
"use client";

import { useEffect, useMemo, useState } from "react";

const API = process.env.NEXT_PUBLIC_API_BASE || "http://127.0.0.1:5000";

type Category = { id:number; name:string; color:string; description?:string; wp_category_id:number };
type ScrapeSite = { id:number; source_url:string; target_category_id:number; enabled:boolean; skip:boolean; ignore_date:boolean };
type Run = any;

export default function SitePage({ params }: { params: { id: string }}) {
  const siteId = useMemo(() => params.id, [params.id]);
  const [categories, setCategories] = useState<Category[]>([]);
  const [scrapes, setScrapes] = useState<ScrapeSite[]>([]);
  const [runs, setRuns] = useState<Run[]>([]);
  const [out, setOut] = useState<string>("");

  function token() { return typeof window !== "undefined" ? localStorage.getItem("token") : null; }

  async function apiFetch(path: string, options: RequestInit = {}) {
    const t = token();
    if (!t) { window.location.href = "/login"; return null; }
    const res = await fetch(`${API}${path}`, {
      ...options,
      headers: {
        ...(options.headers || {}),
        "Content-Type": "application/json",
        "Authorization": `Bearer ${t}`,
      },
    });
    const txt = await res.text();
    if (!res.ok) throw new Error(txt);
    return JSON.parse(txt);
  }

  async function sync() {
    const data = await apiFetch(`/api/sites/${siteId}/sync`, { method:"POST" });
    setOut(JSON.stringify(data, null, 2));
    await loadAll();
  }

  async function loadAll() {
    const c = await apiFetch(`/api/sites/${siteId}/categories`);
    if (c) setCategories(c.categories || []);
    const s = await apiFetch(`/api/sites/${siteId}/scrape-sites`);
    if (s) setScrapes(s.scrape_sites || []);
    const r = await apiFetch(`/api/sites/${siteId}/runs`);
    if (r) setRuns(r.runs || []);
  }

  useEffect(() => { loadAll().catch(e => setOut(String(e))); }, [siteId]);

  async function updateCategory(catId:number, patch: any) {
    const data = await apiFetch(`/api/categories/${catId}`, { method:"PUT", body: JSON.stringify(patch) });
    setOut(JSON.stringify(data, null, 2));
    await loadAll();
  }

  async function addScrape(ev:any) {
    ev.preventDefault();
    const form = new FormData(ev.currentTarget);
    const payload = {
      source_url: String(form.get("source_url")||""),
      target_category_id: Number(form.get("target_category_id")||"0"),
      enabled: form.get("enabled") === "on",
      skip: form.get("skip") === "on",
      ignore_date: form.get("ignore_date") === "on",
    };
    const data = await apiFetch(`/api/sites/${siteId}/scrape-sites`, { method:"POST", body: JSON.stringify(payload) });
    setOut(JSON.stringify(data, null, 2));
    await loadAll();
  }

  async function runPipeline(mode: string) {
    const data = await apiFetch(`/api/sites/${siteId}/run`, { method:"POST", body: JSON.stringify({ mode, max_articles: 5 }) });
    setOut(JSON.stringify(data, null, 2));
    await loadAll();
  }

  async function openRun(runId:number) {
    const data = await apiFetch(`/api/runs/${runId}`);
    setOut(JSON.stringify(data, null, 2));
  }

  return (
    <div>
      <div style={{ display:"flex", justifyContent:"space-between", alignItems:"center", gap:10 }}>
        <h1>Site #{siteId}</h1>
        <div style={{ display:"flex", gap:10 }}>
          <button onClick={sync} style={{ opacity: 0.95 }}>Sync WP</button>
          <button onClick={() => runPipeline("dryrun")}>Run (dryrun)</button>
          <button onClick={() => runPipeline("draft")}>Run (draft)</button>
          <button onClick={() => runPipeline("publish")}>Run (publish)</button>
        </div>
      </div>

      <div style={card}>
        <h2>Categorie (con descrizione)</h2>
        <p style={{ opacity:0.8 }}>La descrizione viene iniettata nel prompt del rewriter.</p>
        {categories.length === 0 ? <p>Nessuna categoria. Premi Sync WP.</p> : null}
        {categories.slice(0, 30).map(c => (
          <div key={c.id} style={{ padding: 10, borderTop:"1px solid rgba(128,128,128,.2)" }}>
            <div style={{ display:"flex", gap:10, alignItems:"center", justifyContent:"space-between" }}>
              <div>
                <strong>{c.name}</strong> <span style={{ opacity:0.7 }}>wp_id={c.wp_category_id} db_id={c.id}</span>
              </div>
              <div style={{ display:"flex", gap:8 }}>
                <input defaultValue={c.color || "#999999"} onBlur={(e)=>updateCategory(c.id,{color:e.target.value})} style={{ width:120, ...input }} />
              </div>
            </div>
            <textarea
              defaultValue={c.description || ""}
              onBlur={(e)=>updateCategory(c.id,{description:e.target.value})}
              rows={2}
              style={{ ...input, marginTop: 8 }}
              placeholder="Descrizione categoria (usata nel prompt)..."
            />
          </div>
        ))}
      </div>

      <div style={card}>
        <h2>Siti da scrappare</h2>
        <form onSubmit={addScrape}>
          <label>Source URL</label>
          <input name="source_url" style={input} placeholder="https://www.theverge.com/tech" />
          <label>Target Category ID (DB)</label>
          <input name="target_category_id" style={input} placeholder="es: 12" />
          <div style={{ display:"flex", gap:14, marginTop: 10, flexWrap:"wrap" }}>
            <label><input type="checkbox" name="enabled" defaultChecked /> enabled</label>
            <label><input type="checkbox" name="skip" /> skip</label>
            <label><input type="checkbox" name="ignore_date" /> ignore_date</label>
          </div>
          <div style={{ marginTop: 10 }}>
            <button type="submit">Aggiungi</button>
          </div>
        </form>

        <h3 style={{ marginTop: 16 }}>Elenco</h3>
        <pre style={pre}>{JSON.stringify(scrapes, null, 2)}</pre>
      </div>

      <div style={card}>
        <h2>Runs</h2>
        {runs.length === 0 ? <p>Nessuna run.</p> : null}
        <ul>
          {runs.map(r => (
            <li key={r.id} style={{ marginBottom: 8 }}>
              <button onClick={() => openRun(r.id)} style={{ marginRight: 8 }}>Apri</button>
              Run #{r.id} — {r.status} — mode={r.mode} — processed={r.stats?.processed} published={r.stats?.published} errors={r.stats?.errors}
            </li>
          ))}
        </ul>
      </div>

      <div style={card}>
        <h2>Output</h2>
        <pre style={pre}>{out}</pre>
      </div>
    </div>
  );
}

const card: React.CSSProperties = { border:"1px solid rgba(128,128,128,.3)", borderRadius: 12, padding: 14, marginBottom: 16 };
const input: React.CSSProperties = { width:"100%", padding: 10, borderRadius: 10, border:"1px solid rgba(128,128,128,.35)", marginTop: 6 };
const pre: React.CSSProperties = { background:"rgba(128,128,128,.12)", padding: 10, borderRadius: 10, overflow:"auto", maxHeight: 360 };
""")

frontend_zip = "/mnt/data/automaticnews_frontend_only.zip"
with zipfile.ZipFile(frontend_zip, "w", zipfile.ZIP_DEFLATED) as z:
    for root, dirs, files in os.walk(frontend):
        for fn in files:
            full = Path(root)/fn
            z.write(full, arcname=str(full.relative_to(frontend)))

backend_zip, frontend_zip
