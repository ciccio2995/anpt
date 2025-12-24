import os
import mimetypes
import time
import requests
from requests.auth import HTTPBasicAuth
from logger import log

def _wp_base_url() -> str:
    # Esempi validi:
    #   WP_BASE_URL=https://www.phonetoday.it/wp-json/wp/v2
    #   WP_SITE_URL=https://www.phonetoday.it  (in questo caso costruisce /wp-json/wp/v2)
    base = os.getenv("WP_BASE_URL", "").strip()
    if base:
        return base.rstrip("/")
    site = os.getenv("WP_SITE_URL", "").strip() or "https://www.phonetoday.it"
    return site.rstrip("/") + "/wp-json/wp/v2"

BASE_URL = _wp_base_url()
POSTS_URL = f"{BASE_URL}/posts"
MEDIA_URL = f"{BASE_URL}/media"


def upload_image(image_url, username, password):
    if not image_url:
        return None

    try:
        headers = {"User-Agent": "Mozilla/5.0"}
        r = requests.get(image_url, headers=headers, timeout=15)
        r.raise_for_status()
        image_data = r.content

        # prova a determinare mimetype e filename
        content_type = r.headers.get("Content-Type", "image/jpeg").split(";")[0].strip()
        ext = mimetypes.guess_extension(content_type) or ".jpg"
        filename = f"image{ext}"
    except Exception as e:
        log(f"Errore nel download dell'immagine: {e}", level="ERROR")
        return None

    headers = {
        "Content-Disposition": f'attachment; filename="{filename}"',
        "Content-Type": content_type or "image/jpeg",
    }

    response = requests.post(
        MEDIA_URL,
        data=image_data,
        headers=headers,
        auth=HTTPBasicAuth(username, password),
        timeout=30
    )

    if response.status_code == 201:
        image_id = response.json().get("id")
        log(f"🖼 Immagine caricata. ID: {image_id}", level="SUCCESS")
        time.sleep(1)
        return image_id

    log(f"Errore nel caricamento immagine: {response.status_code}", level="ERROR")
    try:
        log(response.text, level="ERROR")
    except Exception:
        pass
    return None


def create_article(title, content, username, password, image_url=None, categories=None, author_id=None):
    featured_media_id = upload_image(image_url, username, password) if image_url else None

    post_data = {
        "title": title,
        "content": content,
        "status": "draft"
    }

    if featured_media_id:
        post_data["featured_media"] = featured_media_id

    if categories:
        post_data["categories"] = get_category_ids(categories, username, password)

    if author_id:
        post_data["author"] = author_id

    response = requests.post(POSTS_URL, json=post_data, auth=HTTPBasicAuth(username, password), timeout=30)

    if response.status_code == 201:
        return response.json().get("id")

    log(f"Errore creazione post: {response.status_code}", level="ERROR")
    try:
        log(response.text, level="ERROR")
    except Exception:
        pass
    return None


def publish_article(post_id, username, password):
    if not post_id:
        return False

    update_url = f"{POSTS_URL}/{post_id}"
    update_data = {"status": "publish"}

    response = requests.post(update_url, json=update_data, auth=HTTPBasicAuth(username, password), timeout=30)

    if response.status_code in (200, 201):
        return True

    log(f"Errore nella pubblicazione dell'articolo: {response.status_code}", level="ERROR")
    try:
        log(response.text, level="ERROR")
    except Exception:
        pass
    return False


import html

def get_category_ids(category_names, username, password):
    response = requests.get(f"{BASE_URL}/categories?per_page=100", auth=HTTPBasicAuth(username, password), timeout=30)
    if response.status_code != 200:
        log("Errore nel recupero delle categorie.", level="ERROR")
        return []

    categories = response.json()
    name_to_id = {html.unescape(cat.get("name", "")): cat.get("id") for cat in categories}
    return [name_to_id[name] for name in category_names if name in name_to_id]
