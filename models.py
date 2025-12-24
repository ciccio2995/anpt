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

    mode = db.Column(db.String(16), nullable=False, default="dryrun")   # dryrun|draft|publish
    status = db.Column(db.String(16), nullable=False, default="running") # running|done|error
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