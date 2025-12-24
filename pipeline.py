from __future__ import annotations

from datetime import datetime
from sqlalchemy import select
import sqlalchemy.exc

from db import db
from models import WordpressSite, ScrapeSite, VisitedLink, PipelineRun, ArticleItem, WpCategory
from logger import log
from security import WPCrypto
from wp_client import WPClient

# Existing extractors (project-native)
from SmartLinkExtractor import SmartLinkExtractor
from SmartArticleExtractor import SmartArticleExtractor


def _basic_html_from_text(text: str) -> str:
    lines = [l.strip() for l in (text or "").splitlines() if l.strip()]
    if not lines:
        return "<p>(contenuto vuoto)</p>"
    # limita per evitare pagine infinite
    lines = lines[:120]
    return "<p>" + "</p><p>".join([_escape_html(l) for l in lines]) + "</p>"


def _escape_html(s: str) -> str:
    return (
        s.replace("&", "&amp;")
         .replace("<", "&lt;")
         .replace(">", "&gt;")
    )


def _rewrite_html(site_prompt: str | None, content: str, category_name: str | None = None, category_description: str | None = None) -> str:
    """
    Rewriter:
    - Se DEEPSEEK_API_KEY è configurata, usa LangChain + DeepSeek con un prompt che include eventuale prompt del sito e contesto categoria.
    - Altrimenti genera HTML base.
    """
    from flask import current_app

    deepseek_key = (current_app.config.get("DEEPSEEK_API_KEY") or "").strip()
    deepseek_base = (current_app.config.get("DEEPSEEK_API_BASE") or "https://api.deepseek.com/v1").strip()

    if not deepseek_key:
        return _basic_html_from_text(content)

    try:
        from langchain_openai import ChatOpenAI
        from langchain.prompts import PromptTemplate
    except Exception as e:
        log(f"LangChain non disponibile: {e}", level="WARNING")
        return _basic_html_from_text(content)

    prompt_site = (site_prompt or "").strip()
    cat_name = (category_name or "").strip()
    cat_desc = (category_description or "").strip()

    template = f"""{prompt_site}

Categoria target: "{{category_name}}"
Descrizione categoria: "{{category_description}}"

### Input:
{{content}}

### Output:
Restituisci **esclusivamente** il codice HTML generato, pronto per WordPress. Nessuna spiegazione, nessuna nota.
"""

    llm = ChatOpenAI(
        temperature=0.7,
        model_name="deepseek-chat",
        openai_api_key=deepseek_key,
        openai_api_base=deepseek_base,
    )
    prompt = PromptTemplate(
        input_variables=["content", "category_name", "category_description"],
        template=template,
    )
    chain = prompt | llm
    res = chain.invoke({
        "content": content or "",
        "category_name": cat_name,
        "category_description": cat_desc,
    })
    html = getattr(res, "content", None) or str(res)
    return (html or "").strip() or _basic_html_from_text(content)


def run_pipeline(
    wp_site_id: int,
    user_id: int,
    mode: str = "dryrun",   # dryrun|draft|publish (accetta anche 'preview' come alias di dryrun)
    max_articles: int = 5,
    scrape_site_ids: list[int] | None = None,
) -> int:
    """
    Esegue la pipeline e salva i risultati a DB.
    Ritorna run_id.
    """
    mode = (mode or "dryrun").strip().lower()
    if mode == "preview":
        mode = "dryrun"
    if mode not in {"dryrun", "draft", "publish"}:
        mode = "dryrun"

    max_articles = int(max_articles or 5)
    if max_articles < 1:
        max_articles = 1

    site: WordpressSite | None = db.session.get(WordpressSite, wp_site_id)
    if not site or site.user_id != int(user_id):
        raise ValueError("Site non trovato o non autorizzato")

    run = PipelineRun(wp_site_id=site.id, mode=mode, status="running")
    db.session.add(run)
    db.session.commit()

    wp = None
    try:
        if mode in {"draft", "publish"}:
            from flask import current_app
            crypto = WPCrypto(current_app.config["WP_SECRET_KEY"])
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

        visited = set(
            db.session.execute(select(VisitedLink.link).where(VisitedLink.wp_site_id == site.id)).scalars().all()
        )

        for ss in scrape_sites:
            if ss.skip:
                continue

            try:
                links = SmartLinkExtractor.extract_links(ss.source_url)
            except Exception as e:
                errors += 1
                log(f"RUN {run.id}: errore estrazione link {ss.source_url}: {e}", level="ERROR")
                continue

            total_links += len(links)

            for link in links:
                if processed >= max_articles:
                    break
                if link in visited:
                    continue

                item = ArticleItem(
                    run_id=run.id,
                    wp_site_id=site.id,
                    scrape_site_id=ss.id,
                    source_list_url=ss.source_url,
                    source_article_url=link,
                    target_category_id=ss.target_category_id,
                    status="scraped",
                )
                db.session.add(item)
                db.session.commit()

                try:
                    art = SmartArticleExtractor.extract_from_url(link)
                    if art.get("error"):
                        raise RuntimeError(art["error"])

                    item.extracted_title = art.get("title")
                    item.extracted_image = art.get("image")
                    item.extracted_text = art.get("content")

                    cat = db.session.get(WpCategory, ss.target_category_id)
                    item.rewritten_html = _rewrite_html(
                        site_prompt=site.prompt_article_rewriter,
                        content=item.extracted_text or "",
                        category_name=(cat.name if cat else ""),
                        category_description=(getattr(cat, "description", None) if cat else None),
                    )
                    item.status = "rewritten"
                    db.session.commit()

                    # dryrun: non pubblica e NON marca visited
                    if not wp:
                        processed += 1
                        continue

                    # upload immagine (best-effort)
                    featured_media_id = None
                    if item.extracted_image:
                        try:
                            featured_media_id = wp.upload_media(item.extracted_image)
                        except Exception as eimg:
                            log(f"RUN {run.id}: upload immagine fallito: {eimg}", level="WARNING")

                    # categorie WP: usiamo wp_category_id
                    cat_wp_ids = []
                    author_wp_id = None
                    if cat and cat.wp_category_id:
                        cat_wp_ids = [cat.wp_category_id]
                        # se c'è mapping autori, scegliamo il primo
                        try:
                            if getattr(cat, "selectable_authors", None):
                                author_wp_id = cat.selectable_authors[0].wp_author_id
                        except Exception:
                            author_wp_id = None

                    title = item.extracted_title or "Senza titolo"
                    created = wp.create_post(
                        title=title,
                        content_html=item.rewritten_html,
                        status="draft",
                        featured_media_id=featured_media_id,
                        category_wp_ids=cat_wp_ids,
                        author_wp_id=author_wp_id,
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

                    # marca visited SOLO dopo successo creazione post
                    db.session.add(VisitedLink(wp_site_id=site.id, link=link))
                    try:
                        db.session.commit()
                        visited.add(link)
                    except sqlalchemy.exc.IntegrityError:
                        db.session.rollback()
                        visited.add(link)

                    processed += 1

                except Exception as e:
                    errors += 1
                    item.status = "error"
                    item.error_message = str(e)
                    db.session.commit()
                    log(f"RUN {run.id}: errore su {link}: {e}", level="ERROR")

            if processed >= max_articles:
                break

        run.stats_total_links = total_links
        run.stats_processed = processed
        run.stats_published = published
        run.stats_errors = errors
        run.status = "done"
        run.finished_at = datetime.utcnow()
        db.session.commit()
        return run.id

    except Exception as e:
        run.status = "error"
        run.error_message = str(e)
        run.finished_at = datetime.utcnow()
        db.session.commit()
        raise
