from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import Optional, Any, Tuple

from sqlalchemy import select

from db import db
from logger import log
from models import WordpressSite, WpCategory

# Project-native extractor
from SmartArticleExtractor import SmartArticleExtractor


# -------------------------------------------------------------------
# HTML helpers
# -------------------------------------------------------------------


def _escape_html(s: str) -> str:
    return (
        (s or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def _basic_html_from_text(text: str) -> str:
    lines = [l.strip() for l in (text or "").splitlines() if l.strip()]
    if not lines:
        return "<p>(contenuto vuoto)</p>"
    lines = lines[:120]
    return "<p>" + "</p><p>".join([_escape_html(l) for l in lines]) + "</p>"


def _preview(s: str | None, n: int = 240) -> str:
    if not s:
        return ""
    s = " ".join(s.split())
    return s[:n] + ("..." if len(s) > n else "")


def _safe_json_loads(text: str) -> Any:
    """Parse robusto: prova JSON diretto o estrae il primo blocco {...}."""
    if not text:
        raise ValueError("empty response")
    t = text.strip()
    try:
        return json.loads(t)
    except Exception:
        pass

    m = re.search(r"\{.*\}", t, flags=re.DOTALL)
    if not m:
        raise ValueError("cannot parse json")
    return json.loads(m.group(0))


# -------------------------------------------------------------------
# Extract title from <h1> and remove it from body_html
# -------------------------------------------------------------------

_H1_RE = re.compile(r"(?is)<h1\b[^>]*>(.*?)</h1>")


def _strip_first_h1(html: str) -> Tuple[str, Optional[str]]:
    """
    Estrae il primo <h1>...</h1> dal body HTML, restituisce:
      - html senza quel primo h1
      - titolo testuale (ripulito) oppure None
    """
    if not html:
        return html, None

    m = _H1_RE.search(html)
    if not m:
        return html, None

    h1_inner = m.group(1) or ""
    # Rimuove eventuali tag interni dall'h1 per ottenere solo testo
    title_txt = re.sub(r"(?is)<[^>]+>", " ", h1_inner)
    title_txt = " ".join(title_txt.split()).strip() or None

    # Rimuove SOLO il primo h1 trovato
    cleaned_html = html[:m.start()] + html[m.end():]
    cleaned_html = cleaned_html.strip()

    return cleaned_html, title_txt


# -------------------------------------------------------------------
# DeepSeek (LangChain) helpers
# -------------------------------------------------------------------


def _get_llm_or_none(api_key_override: Optional[str] = None, api_base_override: Optional[str] = None):
    """
    Ritorna un ChatOpenAI configurato su DeepSeek o None se non configurato.

    Precedenza:
      1) api_key_override / api_base_override (passati dalla request)
      2) current_app.config["DEEPSEEK_API_KEY"] / ["DEEPSEEK_API_BASE"]
    """
    from flask import current_app

    key = (api_key_override or "").strip() or (current_app.config.get("DEEPSEEK_API_KEY") or "").strip()
    base = (api_base_override or "").strip() or (current_app.config.get("DEEPSEEK_API_BASE") or "https://api.deepseek.com/v1").strip()

    log(
        "ARTICLE_REWRITE_DEBUG: config "
        f"DEEPSEEK_API_KEY_present={bool(key)} "
        f"DEEPSEEK_API_KEY_len={len(key)} "
        f"DEEPSEEK_API_BASE={base!r}"
    )

    if not key:
        return None

    try:
        from langchain_openai import ChatOpenAI
    except Exception as e:
        log(f"ARTICLE_REWRITE_DEBUG: langchain_openai import failed: {e}", level="WARNING")
        return None

    # Compatibilità multi-versione
    try:
        return ChatOpenAI(model="deepseek-chat", temperature=0.7, api_key=key, base_url=base)
    except TypeError:
        return ChatOpenAI(model_name="deepseek-chat", temperature=0.7, openai_api_key=key, openai_api_base=base)


def _rewrite_html_with_ai(
    prompt_site: str,
    content: str,
    category_name: Optional[str],
    category_description: Optional[str],
    require_ai: bool,
    deepseek_api_key: Optional[str] = None,
    deepseek_api_base: Optional[str] = None,
) -> str:
    """Riscrive content in HTML via DeepSeek. Se AI non disponibile: fallback o errore."""
    llm = _get_llm_or_none(api_key_override=deepseek_api_key, api_base_override=deepseek_api_base)
    if not llm:
        if require_ai:
            raise RuntimeError("DeepSeek non configurato (DEEPSEEK_API_KEY mancante o LangChain non installato)")
        log("ARTICLE_REWRITE_DEBUG: fallback basic_html (AI not available)", level="WARNING")
        return _basic_html_from_text(content)

    prompt_site = (prompt_site or "").strip()
    cat_name = (category_name or "").strip()
    cat_desc = (category_description or "").strip()

    instruction = f"""{prompt_site}

Categoria target: "{cat_name}"
Descrizione categoria: "{cat_desc}"

### Input:
{content}

### Output:
Restituisci ESCLUSIVAMENTE il codice HTML del BODY, pronto per WordPress. Nessuna spiegazione, nessuna nota.
"""

    log("ARTICLE_REWRITE_DEBUG: invoking DeepSeek...", level="INFO")
    res = llm.invoke(instruction)
    text = getattr(res, "content", None) or str(res)
    html = (text or "").strip()

    log(
        "ARTICLE_REWRITE_DEBUG: output "
        f"html_len={len(html)} html_preview={_preview(html, 220)!r}"
    )

    if not html:
        if require_ai:
            raise RuntimeError("DeepSeek ha restituito output vuoto")
        return _basic_html_from_text(content)

    return html


# -------------------------------------------------------------------
# Public service
# -------------------------------------------------------------------


@dataclass
class ArticleRewriteRequest:
    wp_site_id: int
    url: str
    prompt: Optional[str] = None
    category_id: Optional[int] = None          # id interno (WpCategory.id)
    category_wp_id: Optional[int] = None       # id WP (WpCategory.wp_category_id)
    require_ai: bool = True

    # NEW: override per DeepSeek (passabili dal body della chiamata API)
    deepseek_api_key: Optional[str] = None
    deepseek_api_base: Optional[str] = None


def rewrite_article_body_for_site(user_id: int, req: ArticleRewriteRequest) -> dict:
    """Estrae l'articolo, riscrive con AI in base al prompt e restituisce body HTML + meta."""

    t0 = time.time()

    # 1) authorize site
    site = db.session.get(WordpressSite, int(req.wp_site_id))
    if not site or int(site.user_id) != int(user_id):
        raise ValueError("Site non trovato o non autorizzato")

    url = (req.url or "").strip()
    if not url:
        raise ValueError("url obbligatorio")

    # 2) resolve prompt
    prompt = (req.prompt or "").strip()
    if not prompt:
        prompt = (getattr(site, "prompt_article_rewriter", None) or "").strip()
    if not prompt:
        raise ValueError("prompt mancante (passalo nel body o configura prompt_article_rewriter sul sito)")

    # 3) resolve category context (optional)
    cat: Optional[WpCategory] = None
    if req.category_id:
        cat = db.session.get(WpCategory, int(req.category_id))
        if cat and int(cat.wp_site_id) != int(site.id):
            cat = None
    elif req.category_wp_id:
        cat = db.session.execute(
            select(WpCategory).where(
                WpCategory.wp_site_id == int(site.id),
                WpCategory.wp_category_id == int(req.category_wp_id),
            )
        ).scalar_one_or_none()

    log("ARTICLE_REWRITE_DEBUG: start", level="INFO")
    log(f"ARTICLE_REWRITE_DEBUG: site_id={site.id} url={url}")
    log(
        "ARTICLE_REWRITE_DEBUG: ctx "
        f"prompt_len={len(prompt)} "
        f"category={getattr(cat, 'name', None)!r} "
        f"require_ai={bool(req.require_ai)} "
        f"override_key_present={bool((req.deepseek_api_key or '').strip())}"
    )

    # 4) extract
    log("ARTICLE_REWRITE_DEBUG: extracting article...", level="INFO")
    art = SmartArticleExtractor.extract_from_url(url)
    if not isinstance(art, dict):
        raise RuntimeError("Extractor ha restituito un formato non valido")
    if art.get("error"):
        raise RuntimeError(str(art["error"]))

    extracted_title = art.get("title")
    image = art.get("image")
    text = art.get("content") or ""

    log(
        "ARTICLE_REWRITE_DEBUG: extracted "
        f"title={extracted_title!r} image={image!r} text_len={len(text)} text_preview={_preview(text)!r}"
    )

    # 5) rewrite
    html = _rewrite_html_with_ai(
        prompt_site=prompt,
        content=text,
        category_name=(getattr(cat, "name", None) if cat else None),
        category_description=(getattr(cat, "description", None) if cat else None),
        require_ai=bool(req.require_ai),
        deepseek_api_key=req.deepseek_api_key,
        deepseek_api_base=req.deepseek_api_base,
    )

    # 6) take title from <h1> and remove it from body
    html, title_from_h1 = _strip_first_h1(html)
    final_title = title_from_h1 or extracted_title

    elapsed = round(time.time() - t0, 3)
    log(f"ARTICLE_REWRITE_DEBUG: done elapsed_s={elapsed}")

    return {
        "ok": True,
        "body_html": html,
        "category": {
            "id": cat.id if cat else None,
            "wp_category_id": cat.wp_category_id if cat else None,
            "name": cat.name if cat else None,
        },
        "meta": {
            "url": url,
            "title": final_title,
            "image": image,
            "extracted_text_len": len(text),
            "elapsed_s": elapsed,
        },
    }