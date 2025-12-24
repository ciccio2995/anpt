
# wp_client.py
import requests
import mimetypes
from requests.auth import HTTPBasicAuth

class WPClient:
    def __init__(self, base_domain: str, username: str, password: str):
        self.base = base_domain.rstrip("/")
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "AutomaticNewsBot/1.0",
            "Accept": "application/json",
                    })
        self.session.auth = HTTPBasicAuth(username, password)

    def _get(self, path: str, params=None):
        url = f"{self.base}{path}"
        r = self.session.get(url, params=params or {}, timeout=30, allow_redirects=True)
        r.raise_for_status()
        return r.json()

    def _post_json(self, path: str, payload: dict, timeout=60):
        url = f"{self.base}{path}"
        r = self.session.post(url, json=payload, timeout=timeout, allow_redirects=True)
        r.raise_for_status()
        return r.json()

    def list_authors(self):
        return self._get("/wp-json/wp/v2/users", params={"per_page": 100})

    def list_categories(self):
        return self._get("/wp-json/wp/v2/categories", params={"per_page": 100})

    def upload_media(self, image_url: str):
        if not image_url:
            return None
        img = self.session.get(image_url, timeout=30)
        img.raise_for_status()
        ct = img.headers.get("Content-Type", "image/jpeg")
        headers = {
            "Content-Disposition": "attachment; filename=image.jpg",
            "Content-Type": ct,
        }
        r = self.session.post(
            f"{self.base}/wp-json/wp/v2/media",
            data=img.content,
            headers=headers,
            timeout=60
        )
        r.raise_for_status()
        return r.json().get("id")

    def upload_media_file(self, file_bytes: bytes, filename: str, content_type: str | None = None):
        """Upload a media file already available as bytes and return the WP media id."""
        if not file_bytes:
            return None
        if not filename:
            filename = "image.jpg"
        if not content_type:
            content_type = mimetypes.guess_type(filename)[0] or "image/jpeg"
        headers = {
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Content-Type": content_type,
        }
        r = self.session.post(
            f"{self.base}/wp-json/wp/v2/media",
            data=file_bytes,
            headers=headers,
            timeout=60
        )
        r.raise_for_status()
        return r.json().get("id")

    def create_post(self, title: str, content_html: str, status: str, featured_media_id=None, category_wp_ids=None, author_wp_id=None, excerpt: str | None = None, extra_fields: dict | None = None):
        payload = {"title": title, "content": content_html, "status": status}
        if excerpt:
            payload["excerpt"] = excerpt
        if extra_fields:
            payload.update(extra_fields)
        if featured_media_id:
            payload["featured_media"] = featured_media_id
        if category_wp_ids:
            payload["categories"] = category_wp_ids
        if author_wp_id:
            payload["author"] = author_wp_id
        return self._post_json("/wp-json/wp/v2/posts", payload, timeout=90)

    def update_post_status(self, post_id: int, status: str):
        return self._post_json(f"/wp-json/wp/v2/posts/{post_id}", {"status": status}, timeout=60)
