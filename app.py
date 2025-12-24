from flask import Flask
from flask_cors import CORS
from flask_jwt_extended import JWTManager
from flasgger import Swagger

from config import Config
from db import db
from ui import ui


def _migrate_sqlite(db_):
    """Migrazione minima per SQLite: aggiunge colonne mancanti senza Alembic."""
    from sqlalchemy import text as sql_text

    engine = db_.engine
    if engine.dialect.name != "sqlite":
        return

    with engine.connect() as con:
        def _cols(table: str):
            return [row[1] for row in con.execute(sql_text(f"PRAGMA table_info({table})")).fetchall()]

        # wp_categories.description
        cols = _cols("wp_categories")
        if "description" not in cols:
            con.execute(sql_text("ALTER TABLE wp_categories ADD COLUMN description TEXT"))
            con.commit()

        # pipeline_runs.stats_total_links
        cols = _cols("pipeline_runs")
        if "stats_total_links" not in cols:
            con.execute(sql_text("ALTER TABLE pipeline_runs ADD COLUMN stats_total_links INTEGER DEFAULT 0"))
            con.commit()

        # articles extra columns used by the pipeline
        cols = _cols("articles")
        if "scrape_site_id" not in cols:
            con.execute(sql_text("ALTER TABLE articles ADD COLUMN scrape_site_id INTEGER"))
            con.commit()
        if "source_list_url" not in cols:
            con.execute(sql_text("ALTER TABLE articles ADD COLUMN source_list_url TEXT"))
            con.commit()
        if "extracted_text" not in cols:
            con.execute(sql_text("ALTER TABLE articles ADD COLUMN extracted_text TEXT"))
            con.commit()
        if "rewritten_html" not in cols:
            con.execute(sql_text("ALTER TABLE articles ADD COLUMN rewritten_html TEXT"))
            con.commit()


def create_app():
    app = Flask(__name__, static_folder="static", template_folder="templates")
    app.config.from_object(Config)

    # CORS solo per le API
    CORS(app, resources={r"/api/*": {"origins": app.config["CORS_ORIGINS"]}})

    # DB + JWT
    db.init_app(app)
    JWTManager(app)

    # Blueprint
    from api import api
    app.register_blueprint(api)
    app.register_blueprint(ui)

    @app.get("/health")
    def health():
        return {"status": "ok"}

    # DB init
    with app.app_context():
        db.create_all()
        _migrate_sqlite(db)

    # Swagger: deve essere inizializzato DOPO la registrazione delle route
    from swagger_auto import ensure_swagger_docs
    ensure_swagger_docs(app)

    swagger_template = {
        "swagger": "2.0",
        "info": {
            "title": "AutomaticNews API",
            "description": "Backend API per estrazione, riscrittura e pubblicazione su WordPress.",
            "version": "1.0.0",
        },
        "securityDefinitions": {
            "Bearer": {
                "type": "apiKey",
                "name": "Authorization",
                "in": "header",
                "description": "Inserisci: Bearer <JWT>",
            }
        },
    }

    swagger_config = {
        "headers": [],
        "specs": [
            {
                "endpoint": "apispec_1",
                "route": "/apidocs/apispec_1.json",
                "rule_filter": lambda rule: rule.rule.startswith("/api/") or rule.rule.startswith("/health"),
                "model_filter": lambda tag: True,
            }
        ],
        "static_url_path": "/flasgger_static",
        "swagger_ui": True,
        "specs_route": "/apidocs/",
    }

    Swagger(app, config=swagger_config, template=swagger_template)

    return app


if __name__ == "__main__":
    app = create_app()
    #app.run(host="0.0.0.0", port=5000,debug=True, ssl_context=("localhost+2.pem", "localhost+2-key.pem"))
    app.run(host="0.0.0.0", port=5000, debug=True)
