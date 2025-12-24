from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from typing import Any, Optional

from sqlalchemy import select

from logger import log
from db import db
from models import WordpressSite, ScrapeSite, VisitedLink, WpCategory

# Project-native extractors
from SmartLinkExtractor import SmartLinkExtractor
from SmartArticleExtractor import SmartArticleExtractor


# -------------------------------------------------------------------
# Utils: date parsing + safe json
# -------------------------------------------------------------------

_DATE_URL_RE = re.compile(r"/(20\d{2})/(\d{1,2})/(\d{1,2})/")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _parse_date_from_url(url: str) -> Optional[datetime]:
    """Heuristica comune: /YYYY/MM/DD/ nell'URL."""
    if not url:
        return None
    m = _DATE_URL_RE.search(url)
    if not m:
        return None
    try:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        return datetime(y, mo, d, tzinfo=timezone.utc)
    except Exception:
        return None


def _parse_date_any(v: Any) -> Optional[datetime]:
    """Prova a normalizzare possibili formati."""
    if not v:
        return None
    if isinstance(v, datetime):
        if v.tzinfo is None:
            return v.replace(tzinfo=timezone.utc)
        return v.astimezone(timezone.utc)

    if isinstance(v, (int, float)):
        try:
            return datetime.fromtimestamp(float(v), tz=timezone.utc)
        except Exception:
            return None

    if isinstance(v, str):
        s = v.strip()
        for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S%z"):
            try:
                dt = datetime.strptime(s, fmt)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt.astimezone(timezone.utc)
            except Exception:
                continue

        try:
            if s.endswith("Z"):
                s2 = s[:-1]
                dt = datetime.fromisoformat(s2)
                return dt.replace(tzinfo=timezone.utc)
            dt = datetime.fromisoformat(s)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except Exception:
            return None

    return None


def _extract_article_date(article_dict: dict) -> Optional[datetime]:
    """Legge campi tipici restituiti dagli extractor."""
    for k in ("publish_date", "published_at", "date", "datetime", "published", "time"):
        if k in article_dict:
            dt = _parse_date_any(article_dict.get(k))
            if dt:
                return dt
    return None


def _safe_json_loads(text: str) -> Any:
    """Parse robusto: prova a estrarre un oggetto JSON anche se il modello aggiunge testo."""
    if not text:
        raise ValueError("empty response")
    text = text.strip()

    try:
        return json.loads(text)
    except Exception:
        pass

    m = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if m:
        return json.loads(m.group(0))

    raise ValueError("cannot parse json")


# -------------------------------------------------------------------
# DeepSeek filtering
# -------------------------------------------------------------------


def _get_llm():
    """Restituisce un ChatOpenAI configurato per DeepSeek, oppure None se non configurato."""
    from flask import current_app

    key = (current_app.config.get("DEEPSEEK_API_KEY") or "").strip()
    base = (current_app.config.get("DEEPSEEK_API_BASE") or "https://api.deepseek.com/v1").strip()

    log(
        "LINK_FILTER_DEBUG: config "
        f"DEEPSEEK_API_KEY_present={bool(key)} "
        f"DEEPSEEK_API_KEY_len={len(key)} "
        f"DEEPSEEK_API_BASE={base!r}"
    )

    if not key:
        return None

    try:
        from langchain_openai import ChatOpenAI
    except Exception as e:
        log(f"LINK_FILTER_DEBUG: langchain_openai import failed: {e}", level="WARNING")
        return None

    # init compat
    try:
        return ChatOpenAI(model="deepseek-chat", temperature=0.2, api_key=key, base_url=base)
    except TypeError:
        return ChatOpenAI(model_name="deepseek-chat", temperature=0.2, openai_api_key=key, openai_api_base=base)


def _ai_filter_and_classify(
    prompt: str,
    categories: list[dict],
    candidates: list[dict],
) -> list[dict]:
    """Return: [{url, keep, reason, category_wp_id}]"""
    llm = _get_llm()
    if not llm:
        return [
            {
                "url": c["url"],
                "keep": True,
                "reason": "AI disabled (missing DEEPSEEK_API_KEY or langchain)",
                "category_wp_id": None,
            }
            for c in candidates
        ]

    compact_items = []
    for c in candidates:
        compact_items.append(
            {
                "url": c.get("url"),
                "title": (c.get("title") or "")[:160],
                "date": c.get("date_iso"),
                "snippet": (c.get("snippet") or "")[:280],
            }
        )

    cat_list = [
        {
            "wp_category_id": x.get("wp_category_id"),
            "name": x.get("name"),
            "description": (x.get("description") or "")[:240],
        }
        for x in categories
    ]

    instruction = f"""
Sei un assistente che filtra e classifica link di articoli.

PROMPT DI FILTRO (criteri editoriali/tematici):
{prompt}

CATEGORIE DISPONIBILI (scegli SOLO tra queste, usando wp_category_id):
{json.dumps(cat_list, ensure_ascii=False)}

CANDIDATI:
{json.dumps(compact_items, ensure_ascii=False)}

OUTPUT:
Rispondi ESCLUSIVAMENTE con JSON valido in questo formato:
{{
  "items": [
    {{
      "url": "https://...",
      "keep": true/false,
      "reason": "breve motivazione",
      "category_wp_id": 123
    }}
  ]
}}

Regole:
- keep=true solo se il contenuto è coerente con il prompt.
- se keep=true prova sempre a impostare category_wp_id.
- motivazione breve e utile (max 140 caratteri).
"""

    log(f"LINK_FILTER_DEBUG: invoking DeepSeek for {len(compact_items)} items...", level="INFO")
    res = llm.invoke(instruction)
    text = getattr(res, "content", None) or str(res)
    parsed = _safe_json_loads(text)

    items = parsed.get("items", []) if isinstance(parsed, dict) else []
    out = []
    by_url = {c["url"]: c for c in candidates}

    for it in items:
        url = it.get("url")
        if not url or url not in by_url:
            continue
        out.append(
            {
                "url": url,
                "keep": bool(it.get("keep")),
                "reason": (it.get("reason") or "")[:200],
                "category_wp_id": it.get("category_wp_id", None),
            }
        )

    if not out:
        log("LINK_FILTER_DEBUG: DeepSeek returned empty/invalid items -> fallback keep all", level="WARNING")
        out = [
            {"url": c["url"], "keep": True, "reason": "AI returned empty", "category_wp_id": None}
            for c in candidates
        ]

    return out


# -------------------------------------------------------------------
# Public service: extract + filter
# -------------------------------------------------------------------


@dataclass
class LinkFilterRequest:
    wp_site_id: int
    list_url: Optional[str] = None
    scrape_site_id: Optional[int] = None

    max_links_found: int = 80
    max_links_returned: int = 25

    # date filter
    days: int = 7
    keep_unknown_date: bool = True
    enrich_with_article_fetch: bool = True
    max_enrich: int = 25

    # visited filter
    exclude_visited: bool = True

    # AI filter
    use_ai: bool = True
    prompt: Optional[str] = None


def filter_links_for_site(user_id: int, req: LinkFilterRequest) -> dict:
    site = db.session.get(WordpressSite, int(req.wp_site_id))
    if not site or int(site.user_id) != int(user_id):
        raise ValueError("Site non trovato o non autorizzato")

    list_url = (req.list_url or "").strip()
    if req.scrape_site_id and not list_url:
        ss = db.session.get(ScrapeSite, int(req.scrape_site_id))
        if not ss or int(ss.wp_site_id) != int(site.id):
            raise ValueError("ScrapeSite non trovato o non appartenente al sito")
        list_url = ss.source_url

    if not list_url:
        raise ValueError("list_url mancante (passa list_url o scrape_site_id)")

    # categories
    cats = db.session.execute(select(WpCategory).where(WpCategory.wp_site_id == int(site.id))).scalars().all()
    cat_payload = []
    for c in cats:
        cat_payload.append(
            {
                "id": int(c.id),
                "wp_category_id": getattr(c, "wp_category_id", None),
                "name": getattr(c, "name", None),
                "description": getattr(c, "description", None),
            }
        )

    # prompt
    prompt = (req.prompt or "").strip()
    if not prompt:
        prompt = (getattr(site, "prompt_link_filter", None) or "").strip()
    if not prompt:
        prompt = (getattr(site, "prompt_article_rewriter", None) or "").strip()

    log(f"LINK_FILTER: extracting links from {list_url}")
    links = SmartLinkExtractor.extract_links(list_url) or []
    links = links[: int(req.max_links_found or 80)]
    log(f"LINK_FILTER: found={len(links)} (capped={req.max_links_found})")

    visited = set()
    if req.exclude_visited:
        visited = set(
            db.session.execute(select(VisitedLink.link).where(VisitedLink.wp_site_id == int(site.id))).scalars().all()
        )
        log(f"LINK_FILTER: visited loaded={len(visited)}")

    now = _utcnow()
    min_dt = now - timedelta(days=int(req.days or 7))

    candidates = []
    enriched = 0

    for url in links:
        if req.exclude_visited and url in visited:
            continue

        dt = _parse_date_from_url(url)
        title = None
        snippet = None

        if req.enrich_with_article_fetch and enriched < int(req.max_enrich or 25):
            try:
                art = SmartArticleExtractor.extract_from_url(url)
                if isinstance(art, dict) and not art.get("error"):
                    title = art.get("title")
                    snippet = (art.get("content") or "")[:600]
                    dt = dt or _extract_article_date(art)
                enriched += 1
            except Exception as e:
                log(f"LINK_FILTER_DEBUG: enrich failed url={url} err={e}", level="WARNING")

        if dt:
            consider = dt >= min_dt
        else:
            consider = bool(req.keep_unknown_date)

        if not consider:
            continue

        candidates.append(
            {
                "url": url,
                "title": title,
                "date": dt,
                "date_iso": (dt.isoformat() if dt else None),
                "snippet": snippet,
            }
        )

        if len(candidates) >= int(req.max_links_returned or 25) * 3:
            break

    log(
        "LINK_FILTER: after date+visited filter "
        f"candidates={len(candidates)} enriched={enriched} days={req.days} keep_unknown_date={req.keep_unknown_date}"
    )

    if req.use_ai:
        final = []
        batch_size = 10
        for i in range(0, len(candidates), batch_size):
            batch = candidates[i : i + batch_size]
            decisions = _ai_filter_and_classify(prompt=prompt, categories=cat_payload, candidates=batch)
            keep_map = {d["url"]: d for d in decisions}

            for c in batch:
                d = keep_map.get(c["url"])
                if not d or not d.get("keep"):
                    continue

                final.append(
                    {
                        "url": c["url"],
                        "title": c.get("title"),
                        "date": c.get("date_iso"),
                        "reason": d.get("reason"),
                        "category_wp_id": d.get("category_wp_id"),
                    }
                )

                if len(final) >= int(req.max_links_returned or 25):
                    break

            if len(final) >= int(req.max_links_returned or 25):
                break
    else:
        final = [
            {
                "url": c["url"],
                "title": c.get("title"),
                "date": c.get("date_iso"),
                "reason": "AI disabled by request",
                "category_wp_id": None,
            }
            for c in candidates[: int(req.max_links_returned or 25)]
        ]

    log(f"LINK_FILTER: final_returned={len(final)} use_ai={req.use_ai}")

    return {
        "ok": True,
        "wp_site_id": int(site.id),
        "source_list_url": list_url,
        "stats": {
            "total_links_found": len(links),
            "candidates_after_date_visited": len(candidates),
            "returned": len(final),
        },
        "filters": {
            "days": int(req.days),
            "keep_unknown_date": bool(req.keep_unknown_date),
            "exclude_visited": bool(req.exclude_visited),
            "use_ai": bool(req.use_ai),
        },
        "links": final,
    }
