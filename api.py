from flask import Blueprint, request
from flask_jwt_extended import create_access_token, jwt_required, get_jwt_identity
from sqlalchemy import select
import sqlalchemy.exc

from db import db
from models import User, WordpressSite, WpAuthor, WpCategory, ScrapeSite, VisitedLink,PipelineRun, ArticleItem
from security import hash_password, verify_password, WPCrypto
from wp_client import WPClient
api = Blueprint("api", __name__, url_prefix="/api")

def _crypto():
    from flask import current_app
    return WPCrypto("HcZn9VAQc5HoOpMtH1LOINdFaP5jAKg1SvtbyixTVes=")

def _me():
    uid = int(get_jwt_identity())
    return db.session.get(User, uid)

def _require_site_for_user(site_id: int) -> WordpressSite | None:
    site = db.session.get(WordpressSite, site_id)
    if not site:
        return None
    if site.user_id != int(get_jwt_identity()):
        return None
    return site

def _json_error(message: str, status: int = 400, details=None):
    payload = {"ok": False, "error": message}
    if details is not None:
        payload["details"] = details
    return payload, status

@api.get("/debug/status")
@jwt_required()
def debug_status():
    """
    ---
    tags:
      - Debug
    summary: Stato del backend
    description: Endpoint pubblico per verificare che il backend risponda e riportare informazioni di base.
    responses:
      200:
        description: OK
        schema:
          type: object
          properties:
            ok:
              type: boolean
            service:
              type: string
            version:
              type: string
    """
    user = _me()
    sites = db.session.execute(select(WordpressSite).where(WordpressSite.user_id == user.id)).scalars().all()
    return {
        "ok": True,
        "user": {"id": user.id, "email": user.email},
        "counts": {
            "sites": len(sites),
            "authors": sum(len(s.authors) for s in sites),
            "categories": sum(len(s.categories) for s in sites),
            "scrape_sites": sum(len(s.scrape_sites) for s in sites),
            "visited_links": sum(len(s.visited_links) for s in sites),
        }
    }

# ---------- AUTH ----------
@api.post("/auth/register")
def register():
    """
    ---
    tags:
      - Auth
    summary: Registrazione utente
    description: Crea un nuovo utente (email + password).
    parameters:
      - in: body
        name: body
        required: true
        schema:
          type: object
          required: [email, password]
          properties:
            email:
              type: string
              example: "user@example.com"
            password:
              type: string
              example: "passwordSicura123"
    responses:
      200:
        description: Utente creato
        schema:
          type: object
          properties:
            ok:
              type: boolean
      400:
        description: Errore di validazione o utente già esistente
    """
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
    """
    ---
    tags:
      - Auth
    summary: Login
    description: Effettua login e restituisce un JWT Bearer da usare sugli endpoint protetti.
    parameters:
      - in: body
        name: body
        required: true
        schema:
          type: object
          required: [email, password]
          properties:
            email:
              type: string
              example: "user@example.com"
            password:
              type: string
              example: "passwordSicura123"
    responses:
      200:
        description: Token JWT
        schema:
          type: object
          properties:
            ok:
              type: boolean
            access_token:
              type: string
      401:
        description: Credenziali non valide
    """
    data = request.get_json(force=True) or {}
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""

    u = db.session.execute(select(User).where(User.email == email)).scalar_one_or_none()
    if not u or not verify_password(password, u.password_hash):
        return _json_error("credenziali non valide", 401)

    token = create_access_token(identity=str(u.id))
    return {"ok": True, "token": token, "user": {"id": u.id, "email": u.email}}

# ---------- WORDPRESS SITES ----------
@api.get("/sites")
@jwt_required()
def list_sites():
    """
    ---
    tags:
      - WordPress Sites
    summary: Lista WordPress
    description: Restituisce la lista dei siti WordPress configurati per l'utente autenticato.
    security:
      - Bearer: []
    responses:
      200:
        description: Lista dei siti
        schema:
          type: object
          properties:
            ok:
              type: boolean
            sites:
              type: array
              items:
                type: object
    """
    user = _me()
    sites = db.session.execute(select(WordpressSite).where(WordpressSite.user_id == user.id)).scalars().all()
    return {"ok": True, "sites": [serialize_site(s, include_counts=True) for s in sites]}

@api.post("/sites")
@jwt_required()
def create_site():
    """
    ---
    tags:
      - WordPress Sites
    summary: Aggiungi WordPress
    description: Crea un nuovo sito WordPress (dominio + credenziali). La password viene cifrata a riposo.
    security:
      - Bearer: []
    parameters:
      - in: body
        name: body
        required: true
        schema:
          type: object
          required: [domain, wp_username, wp_password]
          properties:
            domain:
              type: string
              example: "phonetoday.it"
            wp_username:
              type: string
              example: "admin"
            wp_password:
              type: string
              example: "app-password-o-basic-auth"
            enabled:
              type: boolean
              example: true
            prompt_link_filter:
              type: string
              example: "Filtra i link..."
            prompt_article_rewriter:
              type: string
              example: "Riscrivi l'articolo..."
    responses:
      200:
        description: Creato
        schema:
          type: object
          properties:
            ok:
              type: boolean
            site:
              type: object
    """
    user = _me()
    data = request.get_json(force=True) or {}
    domain = (data.get("domain") or "").strip()
    wp_username = (data.get("wp_username") or "").strip()
    wp_password = data.get("wp_password") or ""
    prompt_link_filter = data.get("prompt_link_filter")
    prompt_article_rewriter = data.get("prompt_article_rewriter")

    if not domain or not wp_username or not wp_password:
        return _json_error("domain, wp_username, wp_password obbligatori", 400)

    c = _crypto()
    site = WordpressSite(
        user_id=user.id,
        domain=domain,
        wp_username=wp_username,
        wp_password_enc=c.encrypt(wp_password),
        prompt_link_filter=prompt_link_filter,
        prompt_article_rewriter=prompt_article_rewriter,
        enabled=True
    )
    db.session.add(site)
    try:
        db.session.commit()
    except sqlalchemy.exc.IntegrityError:
        db.session.rollback()
        return _json_error("esiste già un sito con questo dominio per l'utente", 409)

    return {"ok": True, "site": serialize_site(site, include_counts=True)}

@api.get("/sites/<int:site_id>")
@jwt_required()
def get_site(site_id):
    """
    ---
    tags:
      - WordPress Sites
    summary: Dettaglio WordPress
    description: Restituisce i dettagli di un singolo sito WordPress.
    security:
      - Bearer: []
    parameters:
      - name: site_id
        in: path
        type: integer
        required: true
    responses:
      200:
        description: OK
      404:
        description: Non trovato
    """
    site = _require_site_for_user(site_id)
    if not site:
        return _json_error("site non trovato", 404)
    return {"ok": True, "site": serialize_site(site, include_counts=True)}

@api.put("/sites/<int:site_id>")
@jwt_required()
def update_site(site_id):
    """
    ---
    tags:
      - WordPress Sites
    summary: Aggiorna WordPress
    description: Aggiorna i parametri del sito WordPress (anche password, che verrà ricifrata).
    security:
      - Bearer: []
    parameters:
      - name: site_id
        in: path
        type: integer
        required: true
      - in: body
        name: body
        required: true
        schema:
          type: object
          properties:
            domain:
              type: string
            wp_username:
              type: string
            wp_password:
              type: string
            enabled:
              type: boolean
            prompt_link_filter:
              type: string
            prompt_article_rewriter:
              type: string
    responses:
      200:
        description: OK
    """
    site = _require_site_for_user(site_id)
    if not site:
        return _json_error("site non trovato", 404)

    data = request.get_json(force=True) or {}
    if "domain" in data:
        site.domain = (data.get("domain") or "").strip()
    if "wp_username" in data:
        site.wp_username = (data.get("wp_username") or "").strip()
    if "wp_password" in data:
        c = _crypto()
        site.wp_password_enc = c.encrypt(data.get("wp_password") or "")
    if "enabled" in data:
        site.enabled = bool(data.get("enabled"))
    if "prompt_link_filter" in data:
        site.prompt_link_filter = data.get("prompt_link_filter")
    if "prompt_article_rewriter" in data:
        site.prompt_article_rewriter = data.get("prompt_article_rewriter")

    db.session.commit()
    return {"ok": True, "site": serialize_site(site, include_counts=True)}

@api.delete("/sites/<int:site_id>")
@jwt_required()
def delete_site(site_id):
    """
    ---
    tags:
      - WordPress Sites
    summary: Elimina WordPress
    description: Elimina il sito WordPress e tutte le entità collegate (categorie, autori, scrape sites, visited links, runs).
    security:
      - Bearer: []
    parameters:
      - name: site_id
        in: path
        type: integer
        required: true
    responses:
      200:
        description: OK
    """
    site = _require_site_for_user(site_id)
    if not site:
        return _json_error("site non trovato", 404)
    db.session.delete(site)
    db.session.commit()
    return {"ok": True}

# ---------- SYNC AUTHORS / CATEGORIES ----------
@api.post("/sites/<int:site_id>/sync")
@jwt_required()
def sync_site(site_id):
    """
    ---
    tags:
      - WordPress Sites
    summary: Sync autori e categorie da WordPress
    description: Legge autori e categorie da WordPress via REST e li salva nel database locale (upsert).
    security:
      - Bearer: []
    parameters:
      - name: site_id
        in: path
        type: integer
        required: true
    responses:
      200:
        description: OK
      400:
        description: Sync fallita (credenziali o permessi)
    """
    site = _require_site_for_user(site_id)
    if not site:
        return _json_error("site non trovato", 404)

    c = _crypto()
    wp_password = c.decrypt(site.wp_password_enc)

    try:
        client = WPClient(site.domain, site.wp_username, wp_password)
        wp_authors = client.list_authors()
        wp_categories = client.list_categories()
    except Exception as e:
        return _json_error("sync fallita (controlla credenziali WP / permessi / basic auth)", 400, details=str(e))

    # Authors upsert
    by_wp_id = {a.wp_author_id: a for a in site.authors}
    new_authors = 0
    for a in wp_authors:
        wp_id = int(a.get("id"))
        name = a.get("name") or a.get("slug") or f"Author {wp_id}"
        slug = a.get("slug")
        if wp_id in by_wp_id:
            by_wp_id[wp_id].name = name
            by_wp_id[wp_id].slug = slug
        else:
            db.session.add(WpAuthor(wp_site_id=site.id, wp_author_id=wp_id, name=name, slug=slug))
            new_authors += 1

    # Categories upsert
    by_wp_cat_id = {c0.wp_category_id: c0 for c0 in site.categories}
    new_categories = 0
    for cat in wp_categories:
        wp_id = int(cat.get("id"))
        name = cat.get("name") or cat.get("slug") or f"Category {wp_id}"
        slug = cat.get("slug")
        if wp_id in by_wp_cat_id:
            by_wp_cat_id[wp_id].name = name
            by_wp_cat_id[wp_id].slug = slug
        else:
            db.session.add(WpCategory(wp_site_id=site.id, wp_category_id=wp_id, name=name, slug=slug, color="#999999"))
            new_categories += 1

    db.session.commit()

    return {
        "ok": True,
        "synced": {
            "authors_total": len(site.authors),
            "categories_total": len(site.categories),
            "authors_added": new_authors,
            "categories_added": new_categories
        }
    }



# ---------- WORDPRESS PUBLISH (manual) ----------
@api.post("/sites/<int:site_id>/wp/publish")
@jwt_required()
def wp_publish_post(site_id: int):
    """
    ---
    tags:
      - WordPress Publish
    summary: Pubblica un post su WordPress
    description: >
      Crea un post su WordPress con contenuto HTML, meta description (salvata come excerpt) e immagine in evidenza.
      Supporta sia multipart/form-data (upload file) sia application/json (image_url o image_base64).
    security:
      - Bearer: []
    consumes:
      - multipart/form-data
      - application/json
    parameters:
      - name: site_id
        in: path
        type: integer
        required: true
      - in: formData
        name: title
        type: string
        required: false
      - in: formData
        name: body_html
        type: string
        required: false
      - in: formData
        name: meta_description
        type: string
        required: false
      - in: formData
        name: status
        type: string
        required: false
        enum: [draft, publish]
      - in: formData
        name: categories
        type: string
        required: false
        description: "IDs categorie WP separati da virgola (es: 12,34)"
      - in: formData
        name: author
        type: string
        required: false
        description: "ID autore WP"
      - in: formData
        name: image
        type: file
        required: false
      - in: formData
        name: image_url
        type: string
        required: false
    responses:
      200:
        description: OK
        schema:
          type: object
          properties:
            ok:
              type: boolean
            wp_post_id:
              type: integer
            wp_link:
              type: string
    """
    """
    Pubblica un articolo su WordPress ricevendo title + body_html + meta_description + immagine.

    Supporta:
      - multipart/form-data (consigliato): title, body_html, meta_description, status, categories, author, image(file), image_url
      - application/json: title, body_html, meta_description, status, categories, author, image_url, image_base64

    Note:
      - meta_description viene salvata come excerpt del post (SEO baseline).
    """
    site = _require_site_for_user(site_id)
    if not site:
        return _json_error("site non trovato", 404)

    # ------ input parsing ------
    title = ""
    body_html = ""
    meta_description = ""
    status = "publish"
    categories_raw = None
    author_raw = None
    image_url = ""
    image_base64 = ""
    image_filename = None
    image_content_type = None
    image_file_bytes = None

    if request.is_json:
        data = request.get_json(force=True) or {}
        title = (data.get("title") or "").strip()
        body_html = data.get("body_html") or data.get("body") or ""
        meta_description = (data.get("meta_description") or data.get("meta_descriptione") or "").strip()
        status = (data.get("status") or "publish").strip().lower()
        categories_raw = data.get("categories")
        author_raw = data.get("author")
        image_url = (data.get("image_url") or "").strip()
        image_base64 = (data.get("image_base64") or data.get("image") or "").strip()
    else:
        title = (request.form.get("title") or "").strip()
        body_html = request.form.get("body_html") or request.form.get("body") or ""
        meta_description = (request.form.get("meta_description") or request.form.get("meta_descriptione") or "").strip()
        status = (request.form.get("status") or "publish").strip().lower()
        categories_raw = request.form.get("categories")
        author_raw = request.form.get("author")
        image_url = (request.form.get("image_url") or "").strip()

        img = request.files.get("image")
        if img and img.filename:
            image_filename = img.filename
            image_content_type = img.mimetype
            image_file_bytes = img.read()

    if status not in {"draft", "publish"}:
        status = "publish"

    if not title or not body_html:
        return _json_error("title e body_html sono obbligatori", 400)

    # ------ parse optional fields ------
    category_wp_ids = None
    if categories_raw:
        try:
            if isinstance(categories_raw, list):
                category_wp_ids = [int(x) for x in categories_raw]
            else:
                category_wp_ids = [int(x.strip()) for x in str(categories_raw).split(",") if x.strip()]
        except Exception:
            return _json_error("categories non valido (usa: 12,34 oppure [12,34])", 400)

    author_wp_id = None
    if author_raw not in (None, "", []):
        try:
            author_wp_id = int(author_raw)
        except Exception:
            return _json_error("author non valido (usa un intero)", 400)

    # ------ init WP client ------
    c = _crypto()
    wp_password = c.decrypt(site.wp_password_enc)
    client = WPClient(site.domain, site.wp_username, wp_password)

    # ------ upload featured image (best effort) ------
    featured_media_id = None
    try:
        if image_file_bytes:
            featured_media_id = client.upload_media_file(
                file_bytes=image_file_bytes,
                filename=image_filename or "image.jpg",
                content_type=image_content_type
            )
        elif image_base64:
            import base64, re, mimetypes

            b64 = image_base64
            ct = None
            fname = None

            # supporta data URI: data:image/png;base64,....
            m = re.match(r"^data:(?P<ct>[^;]+);base64,(?P<b64>.+)$", b64, re.DOTALL)
            if m:
                ct = m.group("ct")
                b64 = m.group("b64")
                ext = mimetypes.guess_extension(ct) or ".jpg"
                fname = f"image{ext}"

            file_bytes = base64.b64decode(b64)
            featured_media_id = client.upload_media_file(
                file_bytes=file_bytes,
                filename=fname or "image.jpg",
                content_type=ct
            )
        elif image_url:
            featured_media_id = client.upload_media(image_url)
    except Exception:
        featured_media_id = None

    # ------ create post ------
    try:
        created = client.create_post(
            title=title,
            content_html=body_html,
            status=status,
            featured_media_id=featured_media_id,
            category_wp_ids=category_wp_ids,
            author_wp_id=author_wp_id,
            excerpt=meta_description or None
        )
        return {
            "ok": True,
            "wp_post_id": created.get("id"),
            "wp_status": created.get("status"),
            "wp_link": created.get("link"),
            "wp_featured_media_id": created.get("featured_media"),
        }
    except Exception as e:
        return _json_error("pubblicazione WP fallita", 400, details=str(e))

# ---------- AUTHORS / CATEGORIES LIST ----------
@api.get("/sites/<int:site_id>/authors")
@jwt_required()
def list_authors(site_id):
    """
    ---
    tags:
      - WordPress Data
    summary: Lista autori WordPress
    description: Restituisce gli autori sincronizzati per un sito WordPress.
    security:
      - Bearer: []
    parameters:
      - name: site_id
        in: path
        type: integer
        required: true
    responses:
      200:
        description: OK
    """
    site = _require_site_for_user(site_id)
    if not site:
        return _json_error("site non trovato", 404)
    return {"ok": True, "authors": [serialize_author(a) for a in site.authors]}

@api.get("/sites/<int:site_id>/categories")
@jwt_required()
def list_categories(site_id):
    """
    ---
    tags:
      - WordPress Data
    summary: Lista categorie WordPress
    description: Restituisce le categorie sincronizzate per un sito WordPress.
    security:
      - Bearer: []
    parameters:
      - name: site_id
        in: path
        type: integer
        required: true
    responses:
      200:
        description: OK
    """
    site = _require_site_for_user(site_id)
    if not site:
        return _json_error("site non trovato", 404)
    return {"ok": True, "categories": [serialize_category(c) for c in site.categories]}

@api.put("/categories/<int:category_id>")
@jwt_required()
def update_category(category_id):
    """
    ---
    tags:
      - WordPress Data
    summary: Aggiorna categoria locale
    description: Aggiorna campi locali della categoria (es. colore, descrizione) associata al sito WordPress.
    security:
      - Bearer: []
    parameters:
      - name: category_id
        in: path
        type: integer
        required: true
      - in: body
        name: body
        required: true
        schema:
          type: object
          properties:
            color:
              type: string
              example: "#999999"
            description:
              type: string
    responses:
      200:
        description: OK
    """
    cat = db.session.get(WpCategory, category_id)
    if not cat:
        return _json_error("categoria non trovata", 404)
    site = _require_site_for_user(cat.wp_site_id)
    if not site:
        return _json_error("non autorizzato", 403)

    data = request.get_json(force=True) or {}
    if "color" in data:
        cat.color = (data.get("color") or "#999999").strip()
    if "description" in data:
        cat.description = data.get("description")

        db.session.commit()
    return {"ok": True, "category": serialize_category(cat)}

# ---------- CATEGORY ↔ AUTHORS ----------
@api.get("/categories/<int:category_id>/selectable-authors")
@jwt_required()
def get_selectable_authors(category_id):
    """
    ---
    tags:
      - WordPress Data
    summary: Autori selezionabili per categoria
    description: Restituisce gli ID degli autori selezionabili per una categoria (relazione many-to-many locale).
    security:
      - Bearer: []
    parameters:
      - name: category_id
        in: path
        type: integer
        required: true
    responses:
      200:
        description: OK
    """
    cat = db.session.get(WpCategory, category_id)
    if not cat:
        return _json_error("categoria non trovata", 404)
    site = _require_site_for_user(cat.wp_site_id)
    if not site:
        return _json_error("non autorizzato", 403)

    return {"ok": True, "author_ids": [a.id for a in cat.selectable_authors]}

@api.put("/categories/<int:category_id>/selectable-authors")
@jwt_required()
def set_selectable_authors(category_id):
    """
    ---
    tags:
      - WordPress Data
    summary: Imposta autori selezionabili per categoria
    description: Imposta la lista di autori selezionabili per una categoria (IDs locali degli autori).
    security:
      - Bearer: []
    parameters:
      - name: category_id
        in: path
        type: integer
        required: true
      - in: body
        name: body
        required: true
        schema:
          type: object
          required: [author_ids]
          properties:
            author_ids:
              type: array
              items:
                type: integer
    responses:
      200:
        description: OK
    """
    cat = db.session.get(WpCategory, category_id)
    if not cat:
        return _json_error("categoria non trovata", 404)
    site = _require_site_for_user(cat.wp_site_id)
    if not site:
        return _json_error("non autorizzato", 403)

    data = request.get_json(force=True) or {}
    author_ids = data.get("author_ids") or []

    allowed = {a.id: a for a in site.authors}
    new_list = []
    for aid in author_ids:
        a = allowed.get(int(aid))
        if a:
            new_list.append(a)

    cat.selectable_authors = new_list
    db.session.commit()
    return {"ok": True, "author_ids": [a.id for a in cat.selectable_authors]}

# ---------- SCRAPE SITES ----------
@api.get("/sites/<int:site_id>/scrape-sites")
@jwt_required()
def list_scrape_sites(site_id):
    """
    ---
    tags:
      - Scrape Sites
    summary: Lista siti web sorgente
    description: Restituisce la lista dei siti sorgente (list_url) configurati per un WordPress.
    security:
      - Bearer: []
    parameters:
      - name: site_id
        in: path
        type: integer
        required: true
    responses:
      200:
        description: OK
    """
    site = _require_site_for_user(site_id)
    if not site:
        return _json_error("site non trovato", 404)
    return {"ok": True, "scrape_sites": [serialize_scrape(s) for s in site.scrape_sites]}

@api.post("/sites/<int:site_id>/scrape-sites")
@jwt_required()
def create_scrape_site(site_id):
    """
    ---
    tags:
      - Scrape Sites
    summary: Aggiungi sito web sorgente
    description: Crea un nuovo ScrapeSite associato a un WordPress (URL lista notizie + categoria target).
    security:
      - Bearer: []
    parameters:
      - name: site_id
        in: path
        type: integer
        required: true
      - in: body
        name: body
        required: true
        schema:
          type: object
          required: [name, list_url]
          properties:
            name:
              type: string
              example: "SmartWorld - News"
            list_url:
              type: string
              example: "https://www.smartworld.it/news"
            enabled:
              type: boolean
              example: true
            target_category_id:
              type: integer
              description: "ID locale WpCategory (tabella wp_categories)"
    responses:
      200:
        description: OK
    """
    site = _require_site_for_user(site_id)
    if not site:
        return _json_error("site non trovato", 404)

    data = request.get_json(force=True) or {}
    source_url = (data.get("source_url") or "").strip()
    target_category_id = data.get("target_category_id")
    enabled = bool(data.get("enabled", True))
    skip = bool(data.get("skip", False))
    ignore_date = bool(data.get("ignore_date", False))

    if not source_url or not target_category_id:
        return _json_error("source_url e target_category_id obbligatori", 400)

    cat = db.session.get(WpCategory, int(target_category_id))
    if not cat or cat.wp_site_id != site.id:
        return _json_error("categoria target non valida", 400)

    ss = ScrapeSite(
        wp_site_id=site.id,
        source_url=source_url,
        target_category_id=cat.id,
        enabled=enabled,
        skip=skip,
        ignore_date=ignore_date,
    )
    db.session.add(ss)
    db.session.commit()
    return {"ok": True, "scrape_site": serialize_scrape(ss)}

@api.put("/scrape-sites/<int:scrape_id>")
@jwt_required()
def update_scrape_site(scrape_id):
    """
    ---
    tags:
      - Scrape Sites
    summary: Aggiorna sito web sorgente
    description: Aggiorna un record ScrapeSite.
    security:
      - Bearer: []
    parameters:
      - name: scrape_id
        in: path
        type: integer
        required: true
      - in: body
        name: body
        required: true
        schema:
          type: object
          properties:
            name:
              type: string
            list_url:
              type: string
            enabled:
              type: boolean
            target_category_id:
              type: integer
    responses:
      200:
        description: OK
    """
    ss = db.session.get(ScrapeSite, scrape_id)
    if not ss:
        return _json_error("scrape site non trovato", 404)
    site = _require_site_for_user(ss.wp_site_id)
    if not site:
        return _json_error("non autorizzato", 403)

    data = request.get_json(force=True) or {}
    if "source_url" in data:
        ss.source_url = (data.get("source_url") or "").strip()
    if "enabled" in data:
        ss.enabled = bool(data.get("enabled"))
    if "skip" in data:
        ss.skip = bool(data.get("skip"))
    if "ignore_date" in data:
        ss.ignore_date = bool(data.get("ignore_date"))
    if "target_category_id" in data:
        cat = db.session.get(WpCategory, int(data.get("target_category_id")))
        if not cat or cat.wp_site_id != site.id:
            return _json_error("categoria target non valida", 400)
        ss.target_category_id = cat.id

    db.session.commit()
    return {"ok": True, "scrape_site": serialize_scrape(ss)}

@api.delete("/scrape-sites/<int:scrape_id>")
@jwt_required()
def delete_scrape_site(scrape_id):
    """
    ---
    tags:
      - Scrape Sites
    summary: Elimina sito web sorgente
    description: Elimina un record ScrapeSite.
    security:
      - Bearer: []
    parameters:
      - name: scrape_id
        in: path
        type: integer
        required: true
    responses:
      200:
        description: OK
    """
    ss = db.session.get(ScrapeSite, scrape_id)
    if not ss:
        return _json_error("scrape site non trovato", 404)
    site = _require_site_for_user(ss.wp_site_id)
    if not site:
        return _json_error("non autorizzato", 403)

    db.session.delete(ss)
    db.session.commit()
    return {"ok": True}

from sqlalchemy import select, func  # assicurati di avere func importato

@api.get("/sites/<int:site_id>/visited-links")
@jwt_required()
def list_visited_links(site_id):
    site = _require_site_for_user(site_id)
    if not site:
        return _json_error("site non trovato", 404)

    # --- pagination params ---
    try:
        page = int(request.args.get("page", 1))
    except Exception:
        page = 1

    try:
        per_page = int(request.args.get("per_page", 50))
    except Exception:
        per_page = 50

    if page < 1:
        page = 1
    if per_page < 1:
        per_page = 50
    if per_page > 200:
        per_page = 200

    offset = (page - 1) * per_page

    # --- total count ---
    total = db.session.execute(
        select(func.count(VisitedLink.id)).where(VisitedLink.wp_site_id == site.id)
    ).scalar_one()

    # --- page items ---
    rows = db.session.execute(
        select(VisitedLink)
        .where(VisitedLink.wp_site_id == site.id)
        .order_by(VisitedLink.id.desc())
        .offset(offset)
        .limit(per_page)
    ).scalars().all()

    visited_links = []
    for v in rows:
        iso = v.first_seen_at.isoformat() if v.first_seen_at else None
        visited_links.append(
            {
                "id": v.id,
                "link": v.link,
                # campo “originale”
                "first_seen_at": iso,
                # alias più chiaro per il frontend
                "visited_at": iso,
            }
        )

    has_more = (offset + len(visited_links)) < int(total)

    return {
        "ok": True,
        "pagination": {
            "page": page,
            "per_page": per_page,
            "total": int(total),
            "has_more": bool(has_more),
            "next_page": (page + 1) if has_more else None,
        },
        "visited_links": visited_links,
    }
@api.delete("/sites/<int:site_id>/visited-links")
@jwt_required()
def delete_visited_link(site_id: int):
    """
    Elimina un visited link per link (o url) nel body JSON.
    Body:
      { "link": "https://..." }
    oppure:
      { "url": "https://..." }
    """
    site = _require_site_for_user(site_id)
    if not site:
        return _json_error("site non trovato", 404)

    data = request.get_json(force=True) or {}
    link = (data.get("link") or data.get("url") or "").strip()
    if not link:
        return _json_error("link obbligatorio", 400)

    v = db.session.execute(
        select(VisitedLink).where(
            VisitedLink.wp_site_id == site.id,
            VisitedLink.link == link
        )
    ).scalar_one_or_none()

    if not v:
        # idempotente: se non esiste, ok=true ma deleted=0
        return {"ok": True, "deleted": 0}

    db.session.delete(v)
    db.session.commit()
    return {"ok": True, "deleted": 1}


@api.post("/sites/<int:site_id>/visited-links")
@jwt_required()
def add_visited_link(site_id):
    """
    ---
    tags:
      - Visited Links
    summary: Aggiungi link visitato
    description: Aggiunge un link ai visited_links (evita duplicati in pipeline).
    security:
      - Bearer: []
    parameters:
      - name: site_id
        in: path
        type: integer
        required: true
      - in: body
        name: body
        required: true
        schema:
          type: object
          required: [url]
          properties:
            url:
              type: string
    responses:
      200:
        description: OK
    """
    site = _require_site_for_user(site_id)
    if not site:
        return _json_error("site non trovato", 404)
    data = request.get_json(force=True) or {}
    link = (data.get("link") or data.get("url") or "").strip()
    if not link:
        return _json_error("link obbligatorio", 400)

    v = VisitedLink(wp_site_id=site.id, link=link)
    db.session.add(v)
    try:
        db.session.commit()
    except sqlalchemy.exc.IntegrityError:
        db.session.rollback()
    return {"ok": True}

# ---------- PIPELINE ----------
@api.post("/sites/<int:site_id>/run")
@jwt_required()
def run_site(site_id: int):
    """
    ---
    tags:
      - Pipeline
    summary: Avvia pipeline
    description: Avvia la pipeline di estrazione/filtraggio/riscrittura/publish per un WordPress.
    security:
      - Bearer: []
    parameters:
      - name: site_id
        in: path
        type: integer
        required: true
      - in: body
        name: body
        required: false
        schema:
          type: object
          properties:
            mode:
              type: string
              enum: [dryrun, publish]
              example: "dryrun"
            max_articles:
              type: integer
              example: 5
            scrape_site_ids:
              type: array
              items:
                type: integer
    responses:
      200:
        description: OK
    """
    # Import locale per evitare circular import quando la pipeline CLI importa create_app
    from pipeline import run_pipeline

    site = _require_site_for_user(site_id)
    if not site:
        return _json_error("site non trovato", 404)

    data = request.get_json(force=True) or {}
    mode = (data.get("mode") or "dryrun").strip()
    # supporta varie chiavi dal frontend
    max_articles = data.get("max_articles")
    if max_articles is None:
        max_articles = data.get("max_articles_per_source")
    if max_articles is None:
        max_articles = data.get("max_per_source")
    max_articles = int(max_articles or 5)

    scrape_site_ids = data.get("scrape_site_ids")
    if scrape_site_ids is not None:
        scrape_site_ids = [int(x) for x in scrape_site_ids]

    run_id = run_pipeline(site.id, int(get_jwt_identity()), mode=mode, max_articles=max_articles, scrape_site_ids=scrape_site_ids)
    return {"ok": True, "run_id": run_id}


# ---------- SCRAPE LINKS (preview + filter) ----------
@api.post("/scrape/links")
@jwt_required()
def scrape_links_preview():
    """
    ---
    tags:
      - Scraping
    summary: Anteprima link estratti (con filtro)
    description: >
      Estrae i link da una list_url (o da uno ScrapeSite) e li filtra per data e/o AI.
      Utile per debug e taratura del filtro prima di lanciare la pipeline.
    security:
      - Bearer: []
    parameters:
      - in: body
        name: body
        required: true
        schema:
          type: object
          required: [wp_site_id]
          properties:
            wp_site_id:
              type: integer
              example: 1
            list_url:
              type: string
              example: "https://www.smartworld.it/news"
            scrape_site_id:
              type: integer
              example: 12
            days:
              type: integer
              example: 7
            keep_unknown_date:
              type: boolean
              example: true
            exclude_visited:
              type: boolean
              example: true
            use_ai:
              type: boolean
              example: false
    responses:
      200:
        description: OK
    """
    data = request.get_json(force=True) or {}

    wp_site_id = data.get("wp_site_id")
    if wp_site_id is None:
        return _json_error("wp_site_id obbligatorio", 400)

    # Import locale (evita circular import)
    from link_filter_api import LinkFilterRequest, filter_links_for_site

    req = LinkFilterRequest(
        wp_site_id=int(wp_site_id),
        list_url=data.get("list_url"),
        scrape_site_id=data.get("scrape_site_id"),

        max_links_found=int(data.get("max_links_found", 80)),
        max_links_returned=int(data.get("max_links_returned", 25)),

        days=int(data.get("days", 7)),
        keep_unknown_date=bool(data.get("keep_unknown_date", True)),
        enrich_with_article_fetch=bool(data.get("enrich_with_article_fetch", True)),
        max_enrich=int(data.get("max_enrich", 25)),

        exclude_visited=bool(data.get("exclude_visited", True)),

        use_ai=bool(data.get("use_ai", True)),
        prompt=data.get("prompt"),
    )

    try:
        result = filter_links_for_site(user_id=int(get_jwt_identity()), req=req)
        return result
    except ValueError as e:
        return _json_error(str(e), 400)
    except Exception as e:
        return _json_error("errore durante scrape/filtraggio", 500, details=str(e))


# ---------- ARTICLE REWRITE (single URL -> rewritten body) ----------
@api.post("/articles/rewrite")
@jwt_required()
def rewrite_article_body():
    """
    ---
    tags:
      - Articles
    summary: Riscrivi articolo da URL
    description: >
      Estrae un articolo da un URL (singolo articolo, non una pagina lista) e lo riscrive.
      Se AI non disponibile e require_ai=true, l'endpoint fallisce.
    security:
      - Bearer: []
    parameters:
      - in: body
        name: body
        required: true
        schema:
          type: object
          required: [wp_site_id, url]
          properties:
            wp_site_id:
              type: integer
              example: 1
            url:
              type: string
              example: "https://www.smartworld.it/qualcosa.html"
            category_id:
              type: integer
              example: 6
            prompt:
              type: string
            require_ai:
              type: boolean
              example: false
    responses:
      200:
        description: OK
      400:
        description: Errore estrazione/riscrittura
    """
    data = request.get_json(force=True) or {}

    wp_site_id = data.get("wp_site_id")
    url = data.get("url")
    if wp_site_id is None or not url:
        return _json_error("wp_site_id e url sono obbligatori", 400)

    # Import locale (evita circular import)
    from article_rewrite_api import ArticleRewriteRequest, rewrite_article_body_for_site

    req = ArticleRewriteRequest(
        wp_site_id=int(wp_site_id),
        url=str(url),
        prompt=data.get("prompt"),
        category_id=(int(data["category_id"]) if data.get("category_id") is not None else None),
        category_wp_id=(int(data["category_wp_id"]) if data.get("category_wp_id") is not None else None),
        require_ai=bool(data.get("require_ai", True)),
    )

    try:
        return rewrite_article_body_for_site(user_id=int(get_jwt_identity()), req=req)
    except ValueError as e:
        return _json_error(str(e), 400)
    except Exception as e:
        return _json_error("errore durante rewrite articolo", 500, details=str(e))

@api.get("/sites/<int:site_id>/runs")
@jwt_required()
def list_runs(site_id: int):
    """
    ---
    tags:
      - Pipeline
    summary: Lista esecuzioni pipeline
    description: Restituisce le esecuzioni (runs) per un WordPress.
    security:
      - Bearer: []
    parameters:
      - name: site_id
        in: path
        type: integer
        required: true
    responses:
      200:
        description: OK
    """
    site = _require_site_for_user(site_id)
    if not site:
        return _json_error("site non trovato", 404)

    runs = db.session.execute(
        select(PipelineRun).where(PipelineRun.wp_site_id == site.id).order_by(PipelineRun.id.desc()).limit(50)
    ).scalars().all()

    return {"ok": True, "runs": [serialize_run(r) for r in runs]}

@api.get("/runs/<int:run_id>")
@jwt_required()
def get_run(run_id: int):
    """
    ---
    tags:
      - Pipeline
    summary: Dettaglio esecuzione pipeline
    description: Restituisce i dettagli di una run (con articoli associati).
    security:
      - Bearer: []
    parameters:
      - name: run_id
        in: path
        type: integer
        required: true
    responses:
      200:
        description: OK
      404:
        description: Non trovato
    """
    run = db.session.get(PipelineRun, run_id)
    if not run:
        return _json_error("run non trovato", 404)

    site = _require_site_for_user(run.wp_site_id)
    if not site:
        return _json_error("non autorizzato", 403)

    return {"ok": True, "run": serialize_run(run, include_articles=True)}

# ---------- SERIALIZERS ----------
def serialize_site(s: WordpressSite, include_counts: bool=False):
    out = {
        "id": s.id,
        "domain": s.domain,
        "wp_username": s.wp_username,
        "enabled": s.enabled,
        "prompt_link_filter": s.prompt_link_filter,
        "prompt_article_rewriter": s.prompt_article_rewriter,
        "created_at": s.created_at.isoformat() if s.created_at else None,
    }
    if include_counts:
        out["counts"] = {
            "authors": len(s.authors),
            "categories": len(s.categories),
            "scrape_sites": len(s.scrape_sites),
            "visited_links": len(s.visited_links),
        }
    return out

def serialize_author(a: WpAuthor):
    return {"id": a.id, "wp_author_id": a.wp_author_id, "name": a.name, "slug": a.slug}

def serialize_category(c: WpCategory):
    return {"id": c.id, "wp_category_id": c.wp_category_id, "name": c.name, "slug": c.slug, "color": c.color, "description": getattr(c, "description", None)}

def serialize_scrape(s: ScrapeSite):
    return {
        "id": s.id,
        "source_url": s.source_url,
        "target_category_id": s.target_category_id,
        "enabled": s.enabled,
        "skip": s.skip,
        "ignore_date": s.ignore_date,
    }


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
