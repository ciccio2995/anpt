from __future__ import annotations

import json
import os
import re
import sys
import time
import threading
from datetime import datetime, timedelta, timezone
from threading import Thread
from typing import Optional

import requests
from dotenv import load_dotenv
from flask import Flask, jsonify, request
from flask_cors import CORS
from requests.auth import HTTPBasicAuth

from RetriveArticle import save_link_to_db, update_last_execution_time, check_if_link_visited
from logger import log, get_logs
from AutomaticNews import AutomaticNews
from SmartLinkExtractor import SmartLinkExtractor
from SmartArticleExtractor import SmartArticleExtractor

# opzionale (non deve bloccare l'avvio)
try:
    from Util import sync_env_files
except Exception:
    def sync_env_files():
        return None

# Estrattore AI (opzionale)
try:
    from ArticleExtractorsAI import EstrattoreArticoli
    AI_MODULE_AVAILABLE = True
except Exception:
    EstrattoreArticoli = None
    AI_MODULE_AVAILABLE = False


load_dotenv()

app = Flask(__name__)
CORS(app, resources={r"/api/*": {"origins": "*"}, r"/start": {"origins": "*"}, r"/stop": {"origins": "*"}, r"/logs": {"origins": "*"}})

process_thread: Optional[Thread] = None
should_stop = False

base_dir = os.path.dirname(os.path.abspath(__file__))
sites_path = os.path.join(base_dir, "sites.json")


def load_sites():
    if os.path.exists(sites_path):
        with open(sites_path, "r", encoding="utf-8") as f:
            return json.load(f)
    return []


def save_sites(sites):
    with open(sites_path, "w", encoding="utf-8") as f:
        json.dump(sites, f, indent=2, ensure_ascii=False)


def _recent_ok(article_date: Optional[str], ignore_date: bool) -> bool:
    """Filtro data:
    - ignore_date=True -> ok
    - ignore_date=False:
        - se manca la data -> ok (per evitare pipeline vuota quando publish_date non è disponibile)
        - se c'è -> richiede >= ieri 00:00 UTC
    """
    if ignore_date:
        return True
    if not article_date:
        return True

    try:
        from dateutil.parser import parse as parse_date
        parsed_date = parse_date(article_date)
        if parsed_date.tzinfo is None:
            parsed_date = parsed_date.replace(tzinfo=timezone.utc)
    except Exception as e:
        log(f"⚠️ Errore parsing data '{article_date}': {e}", level="WARNING")
        return True

    yesterday_midnight = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=1)
    return parsed_date >= yesterday_midnight


def _ai_enabled() -> bool:
    return AI_MODULE_AVAILABLE and bool(os.getenv("DEEPSEEK_API_KEY"))


def _extract_article(url: str) -> dict:
    """Estrae un articolo e normalizza il payload su:
        { url, title, image, content, date }
    """
    # 1) AI extractor (se configurato)
    if _ai_enabled():
        try:
            ai = EstrattoreArticoli()
            a = ai.estrai_articolo(url)
            if a and (a.title or a.text):
                return {
                    "url": url,
                    "title": a.title,
                    "image": a.image,
                    "content": a.text,
                    "date": None
                }
        except Exception as e:
            log(f"⚠️ AI extractor fallito per {url}: {e}", level="WARNING")

    # 2) Fallback: newspaper
    return SmartArticleExtractor.extract_from_url(url)


def run_publication(sites, username, password):
    global should_stop
    should_stop = False

    lock_path = os.path.join(base_dir, "publication.lock")
    with open(lock_path, "w", encoding="utf-8") as f:
        f.write("running")

    try:
        manager = AutomaticNews(username, password)

        for site in sites:
            if should_stop:
                log("🔴 Pubblicazione interrotta manualmente.", level="WARNING")
                break

            if not site.get("enabled", True):
                continue

            ignore_date = site.get("ignoreDate", False)
            url_list = site.get("site") or site.get("url", "")
            categories = site.get("categories", [])

            if not url_list:
                continue

            log(f"🔍 Estrazione link da: {url_list}")
            links = SmartLinkExtractor.extract_links(url_list)

            for link in links:
                if should_stop:
                    break

                if check_if_link_visited(link):
                    log(f"⏭️ Skippato (url già visitato): {link}")
                    continue

                article = _extract_article(link)
                if "error" in article:
                    log(f"⚠️ Errore articolo {link}: {article['error']}", level="WARNING")
                    continue

                if not _recent_ok(article.get("date"), ignore_date):
                    log(f"⏭️ Skippato (data vecchia): {link}")
                    continue

                article["categories"] = categories
                manager.process_article(article)

                save_link_to_db(link)
                time.sleep(1)

        update_last_execution_time()

        if not should_stop:
            log("✅ Pubblicazione completata.", level="SUCCESS")

    finally:
        if os.path.exists(lock_path):
            os.remove(lock_path)
            log("🔓 Rimosso file di lock: pubblicazione terminata.", level="DEBUG")


# ---------------- API ----------------

@app.route("/api/sites", methods=["GET", "POST"])
def sites_api():
    if request.method == "GET":
        return jsonify({"sites": load_sites()})

    new_sites = request.json.get("sites", [])
    save_sites(new_sites)
    return jsonify({"status": "saved"})


@app.route("/start", methods=["POST"])
def start():
    global process_thread

    if process_thread and process_thread.is_alive():
        return jsonify({"status": "already_running"})

    raw_sites = request.json.get("sites", [])
    if isinstance(raw_sites, str):
        site_list = [{"url": s.strip(), "enabled": True} for s in raw_sites.splitlines() if s.strip()]
    else:
        site_list = raw_sites

    save_sites(site_list)
    log("🚀 Pubblicazione avviata.")

    process_thread = Thread(
        target=run_publication,
        args=(site_list, os.getenv("WP_USERNAME"), os.getenv("WP_PASSWORD")),
        daemon=True
    )
    process_thread.start()
    return jsonify({"status": "started"})


@app.route("/stop", methods=["POST"])
def stop():
    global should_stop
    should_stop = True
    log("🛑 Segnale di stop ricevuto.", level="WARNING")
    return jsonify({"status": "stopping"})


@app.route("/logs")
def logs_legacy():
    # compatibilità con FE vecchio
    return jsonify({"logs": get_logs()})


@app.route("/api/logs")
def api_logs():
    level = request.args.get("level")
    return jsonify({"logs": get_logs(level)})


@app.route("/api/categories", methods=["GET", "POST"])
def categories_api():
    categories_file = os.path.join(base_dir, "categories.json")

    if request.method == "GET":
        if os.path.exists(categories_file):
            with open(categories_file, "r", encoding="utf-8") as f:
                return jsonify({"categories": json.load(f)})
        return jsonify({"categories": []})

    new_categories = request.json.get("categories", [])
    with open(categories_file, "w", encoding="utf-8") as f:
        json.dump(new_categories, f, indent=2, ensure_ascii=False)
    return jsonify({"status": "saved"})


@app.route("/api/prompts/<name>", methods=["GET"])
def get_prompt(name):
    prompts_path = os.path.join(base_dir, "prompts.json")
    with open(prompts_path, "r", encoding="utf-8") as f:
        prompts = json.load(f)
    if name in prompts:
        return jsonify(prompts[name])
    return jsonify({"error": "Prompt non trovato"}), 404


from LangchainRewriter import save_prompt

@app.route("/api/prompts/<name>", methods=["POST"])
def update_prompt(name):
    new_template = request.json.get("template", "")
    try:
        save_prompt(name, new_template)
        return jsonify({"status": "ok"})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 400


@app.route("/api/authors", methods=["GET"])
def get_authors():
    wp_user = os.getenv("WP_USERNAME")
    wp_pass = os.getenv("WP_PASSWORD")
    base = os.getenv("WP_SITE_URL", "https://www.phonetoday.it").rstrip("/")
    url = base + "/wp-json/wp/v2/users?per_page=100"

    try:
        response = requests.get(url, auth=HTTPBasicAuth(wp_user, wp_pass), timeout=30)
        response.raise_for_status()
        users = response.json()
        result = [{"id": u["id"], "name": u["name"]} for u in users]
        return jsonify({"authors": result})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ---- ENV editor (compatibilità con la tua UI) ----

@app.route('/api/env', methods=['GET'])
def get_env_variables():
    try:
        sync_env_files()

        env_path = os.path.join(base_dir, '.env')
        variables = {}
        comments = []

        if os.path.exists(env_path):
            with open(env_path, 'r', encoding='utf-8') as file:
                content = file.read()

                comment_lines = re.findall(r'^\s*#.*$', content, re.MULTILINE)
                for line in comment_lines:
                    comments.append(line.strip())

                pattern = r'([A-Za-z0-9_]+)=["\']((?:.|\n|\r)*?)(?<!\\)["\']'
                quoted_vars = re.findall(pattern, content, re.DOTALL)
                for key, value in quoted_vars:
                    value = value.replace('\\"', '"').replace("\\'", "'")
                    variables[key] = value

                simple_pattern = r'^([A-Za-z0-9_]+)=([^"\'\r\n]+)$'
                for line in content.split('\n'):
                    if line.strip() and not line.strip().startswith('#'):
                        simple_match = re.match(simple_pattern, line.strip())
                        if simple_match and simple_match.group(1) not in variables:
                            variables[simple_match.group(1)] = simple_match.group(2)

        return jsonify({'status': 'ok', 'variables': variables, 'comments': comments})

    except Exception as e:
        app.logger.error(f"Errore nel leggere il file .env: {str(e)}")
        return jsonify({'status': 'error', 'message': f"Errore nel leggere il file .env: {str(e)}"}), 500


@app.route('/api/env', methods=['POST'])
def save_env_variables():
    try:
        data = request.json or {}
        variables = data.get('variables', {})
        preserve_comments = data.get('preserveComments', False)

        env_path = os.path.join(base_dir, '.env')

        existing_comments = []
        if preserve_comments and os.path.exists(env_path):
            with open(env_path, 'r', encoding='utf-8') as file:
                content = file.read()
                comment_lines = re.findall(r'^\s*#.*$', content, re.MULTILINE)
                for line in comment_lines:
                    existing_comments.append(line.strip())

        with open(env_path, 'w', encoding='utf-8') as file:
            if preserve_comments:
                for comment in existing_comments:
                    file.write(f"{comment}\n")
                if existing_comments:
                    file.write("\n")

            for key, value in variables.items():
                value = "" if value is None else str(value)
                if '\n' in value or ' ' in value or '=' in value or '"' in value or "'" in value:
                    escaped_value = value.replace('"', '\\"')
                    file.write(f'{key}="{escaped_value}"\n')
                else:
                    file.write(f"{key}={value}\n")

        for key, value in variables.items():
            os.environ[key] = str(value)

        return jsonify({'status': 'ok', 'message': 'Variabili d\'ambiente salvate con successo'})

    except Exception as e:
        app.logger.error(f"Errore nel salvare il file .env: {str(e)}")
        return jsonify({'status': 'error', 'message': f"Errore nel salvare il file .env: {str(e)}"}), 500


@app.route('/api/restart', methods=['POST'])
def restart_application():
    try:
        def restart_after_delay():
            time.sleep(2)
            os.execv(sys.executable, [sys.executable] + sys.argv)

        threading.Thread(target=restart_after_delay, daemon=True).start()
        return jsonify({'status': 'ok', 'message': 'Riavvio in corso...'})

    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500


@app.route('/api/status')
def application_status():
    status = "running" if os.path.exists(os.path.join(base_dir, "publication.lock")) else "idle"
    return jsonify({"status": status})


if __name__ == "__main__":
    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "5000"))
    app.run(host=host, port=port, debug=True)
