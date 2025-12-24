# AutomaticNews Backend (updated)

## Setup
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/Mac: source .venv/bin/activate
pip install -r requirements.txt
```

Create `.env` (see `.env.example`) and start:
```bash
python app.py
```

Healthcheck:
- GET `/health`

## Publish to WordPress API
### Endpoint
- `POST /api/sites/<site_id>/wp/publish`

### Supports
- `multipart/form-data` (recommended) with `image` file upload
- `application/json` with `image_url` or `image_base64`

### Fields
- `title` (required)
- `body_html` (required)
- `meta_description` (optional) -> saved as WP `excerpt`
- `status` (optional) `draft|publish` (default `publish`)
- `categories` (optional) comma-separated WP category IDs (e.g. `12,34`)
- `author` (optional) WP author ID
- `image` (optional) file upload OR `image_url` OR `image_base64`

### Example (multipart)
```bash
curl -X POST "http://localhost:5000/api/sites/1/wp/publish" \
  -H "Authorization: Bearer <JWT>" \
  -F "title=Titolo di prova" \
  -F "body_html=<p>Ciao mondo</p>" \
  -F "meta_description=Meta description qui" \
  -F "status=publish" \
  -F "categories=12,34" \
  -F "author=7" \
  -F "image=@/path/to/image.jpg"
```


## Swagger UI
Dopo l'avvio del server, la documentazione interattiva è disponibile qui:
- `/apidocs/`

### Autenticazione (JWT)
1. Esegui `POST /api/auth/login` per ottenere il token.
2. In Swagger clicca **Authorize** e incolla:
   `Bearer <TOKEN>`
