import base64
import csv
import hashlib
import hmac
import io
import json
import logging
import os
import re
import secrets
import sqlite3
import smtplib
import urllib.error
import urllib.request
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree

from flask import (
    Flask,
    abort,
    flash,
    g,
    jsonify,
    make_response,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename
from werkzeug.exceptions import HTTPException


ROOT = Path(__file__).resolve().parent
with (ROOT / "data" / "tmcorp_company.json").open(encoding="utf-8") as company_file:
    TM_CORP = json.load(company_file)
with (ROOT / "data" / "tmcorp_catalog.json").open(encoding="utf-8") as catalog_file:
    TM_CORP_CATALOG = json.load(catalog_file)
TM_CORP_CATEGORY_COPY = {item["slug"]: item for item in TM_CORP_CATALOG["categories"]}
TM_CORP_CATALOG_VERSION = "tmcorp-2026-12-09-complete-catalog"
TM_CORP_SOURCE_URLS = {
    "vein-finder": "https://www.tmcorp.in/vein-finder.html",
    "energy-saver": "https://www.tmcorp.in/energy-saver.html",
    "dental-equipment": "https://www.tmcorp.in/dental-equipment.html",
    "medical-equipments": "https://www.tmcorp.in/medical-equipments.html",
    "oral-cancer-screening-equipment": "https://www.tmcorp.in/oral-cancer-screening-equipment.html",
    "energy-meter": "https://www.tmcorp.in/energy-meter.html",
    "rvg-sensor": "https://www.tmcorp.in/rvg-sensor.html",
    "timer-switch": "https://www.tmcorp.in/timer-switch.html",
    "air-purifier": "https://www.tmcorp.in/air-purifier.html",
    "automatic-voltage-protector": "https://www.tmcorp.in/automatic-voltage-protector.html",
    "ultra-violet-air-sanitizer": "https://www.tmcorp.in/ultra-violet-air-sanitizer-instakil.html",
    "battery-cooling": "https://www.tmcorp.in/battery-cooler.html",
    "digital-home-ups": "https://www.tmcorp.in/digital-home-ups.html",
    "programmable-digital-timer": "https://www.tmcorp.in/programmable-digital-timer.html",
    "ionizers": "https://www.tmcorp.in/ionizers.html",
}
TM_CORP_PRODUCT_SOURCE_URLS = {
    "dental-rvg-repair-service": "https://www.tmcorp.in/rvg-sensor.html",
}
ASSET_VERSION = hashlib.sha256(
    (ROOT / "static" / "style.css").read_bytes()
    + (ROOT / "static" / "site.js").read_bytes()
    + (ROOT / "static" / "assets" / "technomax-logo.png").read_bytes()
).hexdigest()[:12]
DATABASE = Path(os.environ.get("DATABASE_PATH", ROOT / "instance" / "nova.db"))
SERVICE_UPLOAD_FOLDER = Path(
    os.environ.get("SERVICE_UPLOAD_FOLDER", ROOT / "instance" / "service_uploads")
).resolve()
MAX_SERVICE_ATTACHMENT_BYTES = 8 * 1024 * 1024
SERVICE_STATUSES = ("New", "Assigned", "In Progress", "Waiting for Customer", "Resolved", "Closed")
SERVICE_TYPES = ("installation", "maintenance", "repair", "technical-support", "training", "warranty-support")
SERVICE_CATEGORIES = (
    "Vein Finder", "Energy Saver", "Dental Equipment", "Medical Equipments",
    "Oral Cancer Screening Equipment", "Energy Meter", "Timer Switch",
    "Air Purifier", "Automatic Voltage Protector", "Ultra Violet Air Sanitizer",
    "Battery Cooling", "Digital Home UPS", "Programmable Digital Timer", "Ionizers", "Other",
)
SERVICE_METHODS = ("On-site service", "Remote support", "Either")
SUPPORT_ISSUE_TYPES = (
    "Error or fault", "Configuration", "Connectivity", "Performance", "Installation", "Other",
)
SUPPORT_PRIORITIES = ("Normal", "High", "Urgent")
SERVICE_PAGES = {
    "installation": {
        "label": "Installation",
        "title": "Plan your installation",
        "emphasis": "with clarity.",
        "eyebrow": "INSTALLATION PLANNING",
        "description": "Share your equipment, room, and site-readiness details. We’ll record the request so scope, compatibility, and local availability can be reviewed before any work is scheduled.",
        "points": ("Room and equipment details", "Site readiness and utilities", "Schedule and scope to be confirmed"),
        "faqs": (
            ("What information should I provide?", "Include the equipment model, clinic location, room-readiness details, and any target date."),
            ("Is an installation date guaranteed?", "No. Dates and coverage are confirmed only after the request and site requirements are reviewed."),
        ),
    },
    "maintenance": {
        "label": "Maintenance",
        "title": "Keep care moving with",
        "emphasis": "planned upkeep.",
        "eyebrow": "MAINTENANCE",
        "description": "Request planned maintenance or share a service concern. Equipment model, usage context, and location help establish what support may be appropriate.",
        "points": ("Equipment-specific service request", "Maintenance needs captured clearly", "Coverage and next steps confirmed"),
        "faqs": (
            ("Can I request a maintenance visit?", "Yes. Submit the equipment details and preferred method; availability and scope will be reviewed."),
            ("Do you provide a fixed maintenance schedule?", "No schedule is assumed here. A plan depends on the equipment, supplier terms, and service availability."),
        ),
    },
    "repair": {
        "label": "Equipment repair",
        "title": "Get the right details",
        "emphasis": "before a repair.",
        "eyebrow": "EQUIPMENT REPAIR",
        "description": "Describe the fault and identify the equipment. Add a photo or PDF if it helps explain the issue; a submitted request is not a confirmed appointment.",
        "points": ("Model and serial details", "Issue description and preferred method", "Optional private photo or PDF attachment"),
        "faqs": (
            ("What files can I attach?", "One JPEG, PNG, WebP image, or PDF up to 8 MB. Attachments are available to administrators only."),
            ("How quickly will a repair be arranged?", "Priority is recorded for triage, but no response time or appointment is guaranteed by this form."),
        ),
    },
    "technical-support": {
        "label": "Technical support",
        "title": "Clear answers start with",
        "emphasis": "the right context.",
        "eyebrow": "TECHNICAL SUPPORT",
        "description": "Log a technical question with product and issue details. Priority helps route the request; it does not promise a response time.",
        "points": ("Product and model identification", "Issue type and priority", "Contact details for follow-up"),
        "faqs": (
            ("What should I include?", "Share the product, model, any displayed error, what changed, and the steps already tried. Do not include patient information."),
            ("Does urgent priority guarantee immediate help?", "No. Priority is a routing hint and does not replace emergency, safety, or manufacturer procedures."),
        ),
    },
    "training": {
        "label": "Training",
        "title": "Build confidence around",
        "emphasis": "your equipment.",
        "eyebrow": "EQUIPMENT TRAINING",
        "description": "Tell us what equipment and workflow your team wants to learn. Training format, availability, and any prerequisites are confirmed after review.",
        "points": ("Equipment and audience details", "Requested format and timing", "Training availability confirmed separately"),
        "faqs": (
            ("Can training be requested for a new team?", "Yes. Include the equipment model, team size, and the topics you would like covered."),
            ("Is training included with a product?", "Commercial terms vary. The team will confirm whether training is available and any applicable terms."),
        ),
    },
    "warranty-support": {
        "label": "Warranty support",
        "title": "Start with the product",
        "emphasis": "and its history.",
        "eyebrow": "WARRANTY SUPPORT",
        "description": "Share the model, serial number, purchase date, and available proof of purchase details. Warranty eligibility is subject to supplier terms and verification.",
        "points": ("Serial and purchase details", "Issue description captured", "Eligibility checked against supplier terms"),
        "faqs": (
            ("Does sending a request confirm warranty coverage?", "No. Coverage, exclusions, and claim handling must be verified against the applicable warranty terms."),
            ("What supporting information is useful?", "Provide the purchase date, serial number, seller or invoice reference, and a concise issue description."),
        ),
    },
}
QUOTE_STATUSES = ("New", "Contacted", "Quotation Sent", "Converted", "Closed")
PREFERRED_CONTACT_METHODS = ("Email", "Phone", "WhatsApp")
ORDER_STATUSES = (
    "Received", "Awaiting payment", "Confirmed", "Processing", "Dispatched", "Delivered",
    "Cancelled",
)
logger = logging.getLogger(__name__)
logging.basicConfig(
    level=getattr(logging, os.environ.get("LOG_LEVEL", "INFO").upper(), logging.INFO),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE") == "1",
    MAX_CONTENT_LENGTH=MAX_SERVICE_ATTACHMENT_BYTES + 128 * 1024,
)

def get_db():
    if "db" not in g:
        DATABASE.parent.mkdir(parents=True, exist_ok=True)
        g.db = sqlite3.connect(DATABASE, timeout=15)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA busy_timeout = 15000")
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = get_db()
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS quotes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL, email TEXT NOT NULL, phone TEXT NOT NULL,
            organisation TEXT, product TEXT NOT NULL, quantity INTEGER NOT NULL,
            message TEXT, status TEXT NOT NULL DEFAULT 'New',
            enquiry_id TEXT, city TEXT NOT NULL DEFAULT '', state TEXT NOT NULL DEFAULT '',
            preferred_contact TEXT NOT NULL DEFAULT 'Email',
            customer_id INTEGER REFERENCES customers(id) ON DELETE SET NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS service_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL, email TEXT NOT NULL, phone TEXT NOT NULL,
            equipment TEXT NOT NULL, issue TEXT NOT NULL, location TEXT NOT NULL,
            customer_id INTEGER REFERENCES customers(id) ON DELETE SET NULL,
            status TEXT NOT NULL DEFAULT 'New',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS service_request_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            service_request_id INTEGER NOT NULL REFERENCES service_requests(id) ON DELETE CASCADE,
            event_type TEXT NOT NULL,
            details TEXT NOT NULL DEFAULT '',
            from_status TEXT,
            to_status TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS service_request_notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            service_request_id INTEGER NOT NULL REFERENCES service_requests(id) ON DELETE CASCADE,
            note TEXT NOT NULL,
            author TEXT NOT NULL DEFAULT 'Admin',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS ticket_attachments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            service_request_id INTEGER NOT NULL REFERENCES service_requests(id) ON DELETE CASCADE,
            storage_key TEXT NOT NULL UNIQUE,
            original_name TEXT NOT NULL,
            content_type TEXT NOT NULL,
            file_size INTEGER NOT NULL CHECK (file_size >= 0),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT NOT NULL COLLATE NOCASE UNIQUE,
            password_hash TEXT NOT NULL,
            display_name TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'customer' CHECK (role = 'customer'),
            is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0,1)),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            last_login_at TEXT
        );
        CREATE TABLE IF NOT EXISTS admin_users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL COLLATE NOCASE UNIQUE,
            password_hash TEXT NOT NULL,
            is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0,1)),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            last_login_at TEXT
        );
        CREATE TABLE IF NOT EXISTS customers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT NOT NULL COLLATE NOCASE UNIQUE,
            password_hash TEXT NOT NULL,
            user_id INTEGER UNIQUE REFERENCES users(id) ON DELETE SET NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL, email TEXT NOT NULL, phone TEXT NOT NULL,
            address TEXT NOT NULL, product TEXT NOT NULL, quantity INTEGER NOT NULL,
            unit_price INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'Received',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS order_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
            product_id INTEGER REFERENCES products(id) ON DELETE SET NULL,
            product_name TEXT NOT NULL,
            model_number TEXT NOT NULL DEFAULT '',
            sku TEXT NOT NULL DEFAULT '',
            quantity INTEGER NOT NULL CHECK (quantity BETWEEN 1 AND 100),
            unit_price INTEGER NOT NULL CHECK (unit_price >= 0),
            line_total INTEGER NOT NULL CHECK (line_total >= 0)
        );
        CREATE TABLE IF NOT EXISTS coupons (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            code TEXT NOT NULL COLLATE NOCASE UNIQUE,
            discount_type TEXT NOT NULL CHECK (discount_type IN ('percent','fixed')),
            discount_value INTEGER NOT NULL CHECK (discount_value > 0),
            minimum_subtotal INTEGER NOT NULL DEFAULT 0 CHECK (minimum_subtotal >= 0),
            max_uses INTEGER CHECK (max_uses IS NULL OR max_uses > 0),
            uses_count INTEGER NOT NULL DEFAULT 0 CHECK (uses_count >= 0),
            is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0,1)),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS carts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id INTEGER UNIQUE REFERENCES customers(id) ON DELETE CASCADE,
            session_key TEXT UNIQUE,
            coupon_code TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CHECK (customer_id IS NOT NULL OR session_key IS NOT NULL)
        );
        CREATE TABLE IF NOT EXISTS cart_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            cart_id INTEGER NOT NULL REFERENCES carts(id) ON DELETE CASCADE,
            product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
            quantity INTEGER NOT NULL CHECK (quantity BETWEEN 1 AND 100),
            UNIQUE(cart_id, product_id)
        );
        CREATE TABLE IF NOT EXISTS brands (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE COLLATE NOCASE,
            slug TEXT NOT NULL UNIQUE,
            logo_url TEXT NOT NULL DEFAULT '',
            website_url TEXT NOT NULL DEFAULT '',
            is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0,1)),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            slug TEXT NOT NULL UNIQUE
        );
        CREATE TABLE IF NOT EXISTS products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            slug TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL,
            brand TEXT,
            brand_id INTEGER REFERENCES brands(id) ON DELETE SET NULL,
            model_number TEXT,
            sku TEXT,
            category_id INTEGER NOT NULL REFERENCES categories(id),
            product_type TEXT NOT NULL,
            summary TEXT NOT NULL,
            description TEXT NOT NULL,
            price INTEGER CHECK (price IS NULL OR price >= 0),
            availability TEXT NOT NULL CHECK (availability IN ('in_stock','made_to_order','quote_only','out_of_stock')),
            purchase_mode TEXT NOT NULL CHECK (purchase_mode IN ('direct','quote','both')),
            warranty TEXT NOT NULL DEFAULT '',
            is_published INTEGER NOT NULL DEFAULT 1 CHECK (is_published IN (0,1)),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS product_media (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
            image_url TEXT NOT NULL,
            alt_text TEXT NOT NULL,
            position INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS product_features (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
            content TEXT NOT NULL,
            position INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS product_applications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
            content TEXT NOT NULL,
            position INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS product_specs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
            label TEXT NOT NULL,
            value TEXT NOT NULL,
            position INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS product_accessories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
            content TEXT NOT NULL,
            position INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS product_documents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
            title TEXT NOT NULL,
            url TEXT NOT NULL,
            document_type TEXT NOT NULL DEFAULT 'Manual',
            position INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS product_faqs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
            question TEXT NOT NULL,
            answer TEXT NOT NULL,
            position INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
            provider TEXT NOT NULL,
            provider_order_id TEXT,
            provider_payment_id TEXT UNIQUE,
            amount INTEGER NOT NULL CHECK (amount >= 0),
            currency TEXT NOT NULL DEFAULT 'INR',
            status TEXT NOT NULL,
            signature_verified INTEGER NOT NULL DEFAULT 0 CHECK (signature_verified IN (0,1)),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS quote_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            quote_id INTEGER NOT NULL REFERENCES quotes(id) ON DELETE CASCADE,
            product_id INTEGER REFERENCES products(id) ON DELETE SET NULL,
            product_name TEXT NOT NULL,
            model_number TEXT NOT NULL DEFAULT '',
            quantity INTEGER NOT NULL CHECK (quantity BETWEEN 1 AND 500),
            position INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS quote_notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            quote_id INTEGER NOT NULL REFERENCES quotes(id) ON DELETE CASCADE,
            note TEXT NOT NULL,
            author TEXT NOT NULL DEFAULT 'Admin',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS quote_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            quote_id INTEGER NOT NULL REFERENCES quotes(id) ON DELETE CASCADE,
            event_type TEXT NOT NULL,
            details TEXT NOT NULL DEFAULT '',
            from_status TEXT,
            to_status TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS website_content (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            slug TEXT NOT NULL UNIQUE,
            content_type TEXT NOT NULL CHECK (content_type IN ('page','faq','resource','section')),
            title TEXT NOT NULL,
            body TEXT NOT NULL DEFAULT '',
            is_published INTEGER NOT NULL DEFAULT 0 CHECK (is_published IN (0,1)),
            position INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS testimonials (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            quote TEXT NOT NULL,
            author TEXT NOT NULL,
            organization TEXT NOT NULL DEFAULT '',
            role TEXT NOT NULL DEFAULT '',
            source TEXT NOT NULL DEFAULT '',
            consent_verified INTEGER NOT NULL DEFAULT 0 CHECK (consent_verified IN (0,1)),
            is_published INTEGER NOT NULL DEFAULT 0 CHECK (is_published IN (0,1)),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CHECK (is_published=0 OR consent_verified=1)
        );
        CREATE TABLE IF NOT EXISTS site_settings (
            setting_key TEXT PRIMARY KEY,
            setting_value TEXT NOT NULL,
            is_public INTEGER NOT NULL DEFAULT 0 CHECK (is_public IN (0,1)),
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_products_category ON products(category_id);
        CREATE INDEX IF NOT EXISTS idx_products_brand ON products(brand);
        CREATE INDEX IF NOT EXISTS idx_products_price ON products(price);
        CREATE INDEX IF NOT EXISTS idx_products_published ON products(is_published);
        CREATE INDEX IF NOT EXISTS idx_quote_items_quote ON quote_items(quote_id);
        CREATE INDEX IF NOT EXISTS idx_quote_notes_quote ON quote_notes(quote_id);
        CREATE INDEX IF NOT EXISTS idx_quote_history_quote ON quote_history(quote_id);
        """
    )
    migrate_quote_schema(db)
    migrate_service_schema(db)
    migrate_order_schema(db)
    seed_catalog(db)
    migrate_backend_schema(db)
    db.commit()


def generate_enquiry_id():
    return f"NQ-{datetime.now().strftime('%Y%m%d')}-{secrets.token_urlsafe(12).upper()}"


def generate_service_ticket_id():
    return f"NST-{datetime.now().strftime('%Y%m%d')}-{secrets.token_hex(16).upper()}"


def migrate_quote_schema(db):
    existing_columns = {row["name"] for row in db.execute("PRAGMA table_info(quotes)")}
    additions = {
        "enquiry_id": "TEXT",
        "city": "TEXT NOT NULL DEFAULT ''",
        "state": "TEXT NOT NULL DEFAULT ''",
        "preferred_contact": "TEXT NOT NULL DEFAULT 'Email'",
    }
    for column, definition in additions.items():
        if column not in existing_columns:
            db.execute(f"ALTER TABLE quotes ADD COLUMN {column} {definition}")
    db.execute("UPDATE quotes SET status = 'Quotation Sent' WHERE status = 'Quoted'")
    for row in db.execute("SELECT id FROM quotes WHERE enquiry_id IS NULL OR enquiry_id = ''").fetchall():
        db.execute("UPDATE quotes SET enquiry_id = ? WHERE id = ?", (generate_enquiry_id(), row["id"]))
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_quotes_enquiry_id ON quotes(enquiry_id)")
    db.execute(
        """INSERT INTO quote_history (quote_id,event_type,details,to_status)
           SELECT q.id,'Imported','Existing enquiry record migrated to the quote workspace.',q.status
           FROM quotes q WHERE NOT EXISTS (
               SELECT 1 FROM quote_history h WHERE h.quote_id = q.id
           )"""
    )


def migrate_service_schema(db):
    existing_columns = {row["name"] for row in db.execute("PRAGMA table_info(service_requests)")}
    additions = {
        "ticket_id": "TEXT",
        "service_type": "TEXT NOT NULL DEFAULT 'technical-support'",
        "customer_id": "INTEGER REFERENCES customers(id) ON DELETE SET NULL",
        "clinic_name": "TEXT NOT NULL DEFAULT ''",
        "equipment_category": "TEXT NOT NULL DEFAULT ''",
        "brand": "TEXT NOT NULL DEFAULT ''",
        "model_number": "TEXT NOT NULL DEFAULT ''",
        "serial_number": "TEXT NOT NULL DEFAULT ''",
        "purchase_date": "TEXT",
        "preferred_method": "TEXT NOT NULL DEFAULT 'Either'",
        "issue_type": "TEXT NOT NULL DEFAULT ''",
        "priority": "TEXT NOT NULL DEFAULT 'Normal'",
        "description": "TEXT NOT NULL DEFAULT ''",
        "attachment_key": "TEXT",
        "attachment_name": "TEXT",
    }
    for column, definition in additions.items():
        if column not in existing_columns:
            db.execute(f"ALTER TABLE service_requests ADD COLUMN {column} {definition}")
    db.execute("UPDATE service_requests SET status='Assigned' WHERE status='Scheduled'")
    db.execute("UPDATE service_requests SET status='In Progress' WHERE status='In progress'")
    db.execute("UPDATE service_requests SET clinic_name=location WHERE clinic_name=''")
    db.execute("UPDATE service_requests SET description=issue WHERE description=''")
    for row in db.execute(
        "SELECT id FROM service_requests WHERE ticket_id IS NULL OR ticket_id=''"
    ).fetchall():
        db.execute(
            "UPDATE service_requests SET ticket_id=? WHERE id=?",
            (generate_service_ticket_id(), row["id"]),
        )
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_service_ticket_id ON service_requests(ticket_id)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_service_requests_status ON service_requests(status)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_service_requests_customer ON service_requests(customer_id)")
    db.execute(
        """INSERT INTO service_request_history
           (service_request_id,event_type,details,to_status)
           SELECT sr.id,'Imported','Existing service request migrated to the ticket workspace.',sr.status
           FROM service_requests sr WHERE NOT EXISTS (
               SELECT 1 FROM service_request_history h WHERE h.service_request_id=sr.id
           )"""
    )


def migrate_order_schema(db):
    existing_columns = {row["name"] for row in db.execute("PRAGMA table_info(orders)")}
    additions = {
        "order_number": "TEXT",
        "customer_id": "INTEGER REFERENCES customers(id) ON DELETE SET NULL",
        "subtotal": "INTEGER NOT NULL DEFAULT 0",
        "shipping_amount": "INTEGER NOT NULL DEFAULT 0",
        "tax_amount": "INTEGER NOT NULL DEFAULT 0",
        "discount_amount": "INTEGER NOT NULL DEFAULT 0",
        "total_amount": "INTEGER NOT NULL DEFAULT 0",
        "coupon_code": "TEXT",
        "currency": "TEXT NOT NULL DEFAULT 'INR'",
        "payment_status": "TEXT NOT NULL DEFAULT 'not_applicable'",
        "payment_provider": "TEXT",
        "gateway_order_id": "TEXT",
        "gateway_payment_id": "TEXT",
        "billing_name": "TEXT NOT NULL DEFAULT ''",
        "billing_email": "TEXT NOT NULL DEFAULT ''",
        "billing_phone": "TEXT NOT NULL DEFAULT ''",
        "billing_address": "TEXT NOT NULL DEFAULT ''",
        "billing_city": "TEXT NOT NULL DEFAULT ''",
        "billing_state": "TEXT NOT NULL DEFAULT ''",
        "billing_postal_code": "TEXT NOT NULL DEFAULT ''",
        "billing_country": "TEXT NOT NULL DEFAULT 'India'",
        "shipping_name": "TEXT NOT NULL DEFAULT ''",
        "shipping_phone": "TEXT NOT NULL DEFAULT ''",
        "shipping_address": "TEXT NOT NULL DEFAULT ''",
        "shipping_city": "TEXT NOT NULL DEFAULT ''",
        "shipping_state": "TEXT NOT NULL DEFAULT ''",
        "shipping_postal_code": "TEXT NOT NULL DEFAULT ''",
        "shipping_country": "TEXT NOT NULL DEFAULT 'India'",
    }
    for column, definition in additions.items():
        if column not in existing_columns:
            db.execute(f"ALTER TABLE orders ADD COLUMN {column} {definition}")
    for row in db.execute(
        "SELECT id FROM orders WHERE order_number IS NULL OR order_number = ''"
    ).fetchall():
        db.execute(
            "UPDATE orders SET order_number = ?, payment_status = 'not_applicable' WHERE id = ?",
            (generate_order_number(), row["id"]),
        )
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_orders_order_number ON orders(order_number)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_orders_customer ON orders(customer_id, created_at)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_orders_gateway_order ON orders(gateway_order_id)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_order_items_order ON order_items(order_id)")


def generate_order_number():
    return f"NM-{datetime.now().strftime('%Y%m%d')}-{secrets.token_hex(8).upper()}"


def absolute_site_url(path):
    configured_url = os.environ.get("SITE_URL", "").strip()
    if configured_url:
        parsed_url = urlsplit(configured_url)
        if (
            parsed_url.scheme not in {"http", "https"}
            or not parsed_url.netloc
            or parsed_url.username
            or parsed_url.password
            or parsed_url.query
            or parsed_url.fragment
            or parsed_url.path not in {"", "/"}
        ):
            raise ValueError("SITE_URL must be an absolute site origin without a path, query, or fragment.")
        base_url = configured_url.rstrip("/")
    else:
        base_url = request.url_root.rstrip("/")
    return f"{base_url}/{path.lstrip('/')}"


def breadcrumb_structured_data(items):
    return {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {
                "@type": "ListItem",
                "position": position,
                "name": label,
                "item": absolute_site_url(path),
            }
            for position, (label, path) in enumerate(items, start=1)
        ],
    }


def slugify(value):
    slug = re.sub(r"[^a-z0-9]+", "-", value.casefold()).strip("-")
    return slug or "brand"


def migrate_backend_schema(db):
    migrations = {
        "customers": {"user_id": "INTEGER REFERENCES users(id) ON DELETE SET NULL"},
        "products": {"brand_id": "INTEGER REFERENCES brands(id) ON DELETE SET NULL"},
        "quotes": {"customer_id": "INTEGER REFERENCES customers(id) ON DELETE SET NULL"},
    }
    for table, additions in migrations.items():
        existing_columns = {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}
        for column, definition in additions.items():
            if column not in existing_columns:
                db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

    db.execute(
        """INSERT OR IGNORE INTO users (email,password_hash,display_name,role,is_active)
           SELECT email,password_hash,name,'customer',1 FROM customers"""
    )
    db.execute(
        """UPDATE customers SET user_id=(
               SELECT users.id FROM users WHERE users.email=customers.email COLLATE NOCASE
           ) WHERE user_id IS NULL"""
    )
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_customers_user ON customers(user_id)")

    brand_names = [
        row["brand"]
        for row in db.execute(
            """SELECT DISTINCT TRIM(brand) AS brand FROM products
               WHERE brand IS NOT NULL AND TRIM(brand)!='' ORDER BY brand COLLATE NOCASE"""
        ).fetchall()
    ]
    for name in brand_names:
        base_slug = slugify(name)
        candidate = base_slug
        suffix = 2
        while True:
            collision = db.execute(
                "SELECT name FROM brands WHERE slug=?", (candidate,)
            ).fetchone()
            if collision is None or collision["name"].casefold() == name.casefold():
                break
            candidate = f"{base_slug}-{suffix}"
            suffix += 1
        db.execute(
            "INSERT OR IGNORE INTO brands (name,slug) VALUES (?,?)", (name, candidate)
        )
    db.execute(
        """UPDATE products SET brand_id=(
               SELECT brands.id FROM brands WHERE brands.name=products.brand COLLATE NOCASE
           ) WHERE brand IS NOT NULL AND brand_id IS NULL"""
    )
    db.execute("CREATE INDEX IF NOT EXISTS idx_products_brand_id ON products(brand_id)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_carts_customer ON carts(customer_id)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_cart_items_cart ON cart_items(cart_id)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_payments_order ON payments(order_id)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_ticket_attachments_request ON ticket_attachments(service_request_id)")

    db.execute(
        """INSERT INTO payments
           (order_id,provider,provider_order_id,provider_payment_id,amount,currency,status,
            signature_verified)
           SELECT o.id,o.payment_provider,o.gateway_order_id,o.gateway_payment_id,
                  o.total_amount,o.currency,o.payment_status,0
           FROM orders o
           WHERE o.payment_provider IS NOT NULL AND o.gateway_order_id IS NOT NULL
             AND NOT EXISTS (
               SELECT 1 FROM payments p
               WHERE p.order_id=o.id AND p.provider_order_id=o.gateway_order_id
             )"""
    )
    db.execute(
        """INSERT INTO ticket_attachments
           (service_request_id,storage_key,original_name,content_type,file_size)
           SELECT sr.id,sr.attachment_key,sr.attachment_name,
                  CASE lower(substr(sr.attachment_key,instr(sr.attachment_key,'.')+1))
                    WHEN 'jpg' THEN 'image/jpeg' WHEN 'jpeg' THEN 'image/jpeg'
                    WHEN 'png' THEN 'image/png' WHEN 'webp' THEN 'image/webp'
                    WHEN 'pdf' THEN 'application/pdf' ELSE 'application/octet-stream' END,
                  0
           FROM service_requests sr
           WHERE sr.attachment_key IS NOT NULL AND sr.attachment_key!=''
             AND NOT EXISTS (
               SELECT 1 FROM ticket_attachments a WHERE a.storage_key=sr.attachment_key
             )"""
    )
    username = clean(os.environ.get("ADMIN_USERNAME", "admin"), 80)
    bootstrap_password = os.environ.get("ADMIN_PASSWORD", "")
    if (
        username
        and len(bootstrap_password) >= 12
        and db.execute("SELECT 1 FROM admin_users WHERE username=? COLLATE NOCASE", (username,)).fetchone() is None
    ):
        db.execute(
            """INSERT INTO admin_users (username,password_hash,is_active)
               VALUES (?,?,1)""",
            (username, generate_password_hash(bootstrap_password)),
        )
class StoreConfigurationError(ValueError):
    pass


class PaymentGatewayError(RuntimeError):
    pass


def razorpay_credentials():
    key_id = os.environ.get("RAZORPAY_KEY_ID", "").strip()
    key_secret = os.environ.get("RAZORPAY_KEY_SECRET", "").strip()
    if bool(key_id) != bool(key_secret):
        raise StoreConfigurationError("Both Razorpay credentials must be configured.")
    return (key_id, key_secret) if key_id and key_secret else None


def store_is_live():
    return os.environ.get("STORE_LIVE") == "1"


def store_pricing_settings():
    try:
        shipping = int(os.environ.get("SHIPPING_FLAT_RATE", "0"))
        free_shipping_threshold = os.environ.get("FREE_SHIPPING_THRESHOLD", "").strip()
        free_shipping_threshold = int(free_shipping_threshold) if free_shipping_threshold else None
        tax_rate = Decimal(os.environ.get("TAX_RATE_PERCENT", "0"))
    except (ValueError, InvalidOperation) as error:
        raise StoreConfigurationError("Shipping and tax settings must be valid numbers.") from error
    if shipping < 0 or (free_shipping_threshold is not None and free_shipping_threshold < 0):
        raise StoreConfigurationError("Shipping settings cannot be negative.")
    if not tax_rate.is_finite() or tax_rate < 0 or tax_rate > 100:
        raise StoreConfigurationError("TAX_RATE_PERCENT must be between 0 and 100.")
    return shipping, free_shipping_threshold, tax_rate


def resolve_coupon(code, subtotal):
    if not code:
        return None
    coupon = get_db().execute(
        "SELECT * FROM coupons WHERE code = ? COLLATE NOCASE AND is_active = 1",
        (code,),
    ).fetchone()
    if coupon is None:
        return None
    if coupon["minimum_subtotal"] > subtotal:
        return None
    if coupon["max_uses"] is not None and coupon["uses_count"] >= coupon["max_uses"]:
        return None
    return coupon


def calculate_order_totals(subtotal, coupon_code=None):
    shipping_rate, free_shipping_threshold, tax_rate = store_pricing_settings()
    coupon = resolve_coupon(coupon_code, subtotal)
    if coupon_code and coupon is None:
        raise ValueError("This coupon is invalid, inactive, or no longer available for this subtotal.")
    discount = 0
    if coupon:
        if coupon["discount_type"] == "percent":
            discount = int(
                (Decimal(subtotal) * Decimal(coupon["discount_value"]) / Decimal(100)).quantize(
                    Decimal("1"), rounding=ROUND_HALF_UP
                )
            )
        else:
            discount = min(subtotal, coupon["discount_value"])
    shipping = 0 if free_shipping_threshold is not None and subtotal >= free_shipping_threshold else shipping_rate
    taxable_amount = max(0, subtotal - discount) + shipping
    tax = int((Decimal(taxable_amount) * tax_rate / Decimal(100)).quantize(
        Decimal("1"), rounding=ROUND_HALF_UP
    ))
    return {
        "subtotal": subtotal,
        "shipping": shipping,
        "tax": tax,
        "discount": discount,
        "total": subtotal + shipping + tax - discount,
        "coupon": coupon,
    }


def razorpay_request(method, path, payload=None):
    credentials = razorpay_credentials()
    if credentials is None:
        raise StoreConfigurationError("Online payments are not configured.")
    key_id, key_secret = credentials
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    request_object = urllib.request.Request(
        f"https://api.razorpay.com/v1/{path.lstrip('/')}",
        data=body,
        method=method,
        headers={
            "Authorization": "Basic " + base64.b64encode(f"{key_id}:{key_secret}".encode()).decode(),
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request_object, timeout=15) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        logger.warning("Razorpay API returned HTTP %s.", error.code)
        raise PaymentGatewayError("The payment provider could not complete the request.") from error
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
        logger.warning("Razorpay API request failed: %s", type(error).__name__)
        raise PaymentGatewayError("The payment provider is temporarily unavailable.") from error
    if not isinstance(result, dict):
        raise PaymentGatewayError("The payment provider returned an invalid response.")
    return result


def create_razorpay_order(order_number, total):
    amount = total * 100
    result = razorpay_request(
        "POST",
        "/orders",
        {"amount": amount, "currency": "INR", "receipt": order_number},
    )
    if (
        not isinstance(result.get("id"), str)
        or not re.fullmatch(r"order_[A-Za-z0-9]+", result.get("id", ""))
        or result.get("amount") != amount
        or result.get("currency") != "INR"
    ):
        raise PaymentGatewayError("The payment provider returned mismatched order details.")
    return result["id"]


def seed_catalog(db):
    seeded = db.execute(
        "SELECT setting_value FROM site_settings WHERE setting_key='catalog_seed_version'"
    ).fetchone()
    if seeded and seeded["setting_value"] == TM_CORP_CATALOG_VERSION:
        return
    for category in TM_CORP_CATALOG["categories"]:
        db.execute("INSERT OR IGNORE INTO categories (name,slug) VALUES (?,?)", (category["name"], category["slug"]))
    legacy_sample_slugs = (
        "aura-dental-chair",
        "orion-intraoral-scanner",
        "pulse-autoclave",
        "halo-curing-light",
        "nova-portable-x-ray",
        "aero-oil-free-compressor",
    )
    db.executemany(
        "UPDATE products SET is_published=0,updated_at=CURRENT_TIMESTAMP WHERE slug=?",
        ((slug,) for slug in legacy_sample_slugs),
    )
    for item in TM_CORP_CATALOG["products"]:
        category_id = db.execute("SELECT id FROM categories WHERE slug = ?", (item["category"],)).fetchone()["id"]
        product_values = (
            item["name"], item["brand"], item["model_number"], item["sku"], category_id,
            item["product_type"], item["summary"], item["description"], item["price"],
            item["availability"], item["purchase_mode"], item["warranty"],
        )
        existing = db.execute("SELECT id FROM products WHERE slug=?", (item["slug"],)).fetchone()
        if existing:
            product_id = existing["id"]
            db.execute(
                """UPDATE products SET name=?,brand=?,model_number=?,sku=?,category_id=?,
                   product_type=?,summary=?,description=?,price=?,availability=?,purchase_mode=?,
                   warranty=?,is_published=1,updated_at=CURRENT_TIMESTAMP WHERE id=?""",
                product_values + (product_id,),
            )
        else:
            cursor = db.execute(
                """INSERT INTO products
                   (slug,name,brand,model_number,sku,category_id,product_type,summary,description,price,
                    availability,purchase_mode,warranty)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (item["slug"],) + product_values,
            )
            product_id = cursor.lastrowid
        for table in (
            "product_media", "product_features", "product_applications", "product_specs",
            "product_accessories", "product_documents", "product_faqs",
        ):
            db.execute(f"DELETE FROM {table} WHERE product_id=?", (product_id,))
        related_rows = (
            (
                "product_media",
                ("image_url", "alt_text"),
                [{"image_url": image["url"], "alt_text": image["alt"]} for image in item["images"]],
            ),
            ("product_features", ("content",), [{"content": value} for value in item["features"]]),
            ("product_applications", ("content",), [{"content": value} for value in item["applications"]]),
            ("product_specs", ("label", "value"), item["specifications"]),
            ("product_accessories", ("content",), [{"content": value} for value in item["accessories"]]),
            ("product_faqs", ("question", "answer"), item["faqs"]),
        )
        for table, columns, rows in related_rows:
            column_names = ",".join(columns)
            placeholders = ",".join("?" for _ in range(len(columns) + 2))
            for position, row in enumerate(rows):
                values = [product_id] + [row[column] for column in columns] + [position]
                db.execute(
                    f"INSERT INTO {table} (product_id,{column_names},position) VALUES ({placeholders})",
                    values,
                )
        for position, document in enumerate(item["manuals"]):
            db.execute(
                "INSERT INTO product_documents (product_id,title,url,document_type,position) VALUES (?,?,?,?,?)",
                (product_id, document["title"], document["url"], document.get("type", "Manual"), position),
            )
        source_url = TM_CORP_PRODUCT_SOURCE_URLS.get(
            item["slug"], TM_CORP_SOURCE_URLS[item["category"]]
        )
        db.execute(
            """INSERT INTO product_documents
               (product_id,title,url,document_type,position) VALUES (?,?,?,?,?)""",
            (product_id, "Original TMCorp product listing", source_url, "Source listing", len(item["manuals"])),
        )
    default_settings = (
        ("site_name", TM_CORP["name"], 1),
        ("company_name", TM_CORP["name"], 1),
        ("contact_phone", TM_CORP["phone"], 1),
        ("contact_address", TM_CORP["address"], 1),
        ("gst_number", TM_CORP["gst_number"], 1),
    )
    for key, value, is_public in default_settings:
        db.execute(
            """INSERT INTO site_settings (setting_key,setting_value,is_public)
               VALUES (?,?,?) ON CONFLICT(setting_key) DO UPDATE SET
               setting_value=CASE WHEN setting_key IN ('site_name','company_name')
                                       AND setting_value IN ('NOVA','NOVA Medical','NOVA Medical Systems')
                                  THEN excluded.setting_value ELSE setting_value END,
               is_public=excluded.is_public""",
            (key, value, is_public),
        )
    db.execute(
        """INSERT INTO site_settings (setting_key,setting_value,is_public)
           VALUES ('catalog_seed_version',?,0)
           ON CONFLICT(setting_key) DO UPDATE SET setting_value=excluded.setting_value""",
        (TM_CORP_CATALOG_VERSION,),
    )


@app.before_request
def ensure_database_and_csrf():
    init_db()
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    if request.method in {"POST", "PUT", "PATCH", "DELETE"} and request.path != "/payments/razorpay/webhook":
        supplied = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token", "")
        if not hmac.compare_digest(supplied, session["csrf_token"]):
            abort(400, description="Form expired. Refresh the page and try again.")


@app.context_processor
def inject_template_values():
    db = get_db()
    cart_items = get_cart_items()
    quote_items = session.get("quote_cart", {})
    private_prefixes = (
        "/admin", "/account", "/cart", "/checkout", "/orders/",
        "/quote-cart", "/request-quote/confirmation/", "/service-tickets/",
    )
    is_private_page = any(
        request.path == prefix.rstrip("/") or request.path.startswith(prefix)
        for prefix in private_prefixes
    )
    has_catalog_filters = request.path.startswith("/products") and bool(request.args)
    cart_preview = []
    if cart_items:
        placeholders = ",".join("?" for _ in cart_items)
        rows = get_db().execute(
            f"""SELECT slug,name,price FROM products
                WHERE is_published = 1 AND slug IN ({placeholders})""",
            tuple(cart_items),
        ).fetchall()
        by_slug = {row["slug"]: row for row in rows}
        cart_preview = [
            {
                "slug": slug,
                "name": by_slug[slug]["name"],
                "quantity": quantity,
                "price": by_slug[slug]["price"],
            }
            for slug, quantity in cart_items.items()
            if slug in by_slug
        ]
    return {
        "csrf_token": session.get("csrf_token", ""),
        "admin_username": clean(os.environ.get("ADMIN_USERNAME", "admin"), 80),
        "public_settings": {
            row["setting_key"]: row["setting_value"]
            for row in db.execute(
                "SELECT setting_key,setting_value FROM site_settings WHERE is_public=1"
            ).fetchall()
        },
        "cart_count": sum(cart_items.values()) if isinstance(cart_items, dict) else 0,
        "cart_preview": cart_preview[:5],
        "cart_preview_total": sum(
            (item["price"] or 0) * item["quantity"] for item in cart_preview
        ),
        "store_live": store_is_live(),
        "company": TM_CORP,
        "catalog_categories": fetch_catalog_categories(),
        "asset_version": ASSET_VERSION,
        "robots_meta": "noindex,nofollow" if is_private_page else (
            "noindex,follow" if has_catalog_filters else "index,follow"
        ),
        "seo_canonical_url": absolute_site_url(request.path),
        "quote_count": sum(
            item.get("quantity", 0)
            for item in quote_items.values()
            if isinstance(item, dict) and isinstance(item.get("quantity"), int)
        ) if isinstance(quote_items, dict) else 0,
    }


@app.errorhandler(HTTPException)
def handle_http_exception(error):
    if request.path.startswith("/api/v1/"):
        return jsonify({"error": error.name, "message": error.description}), error.code
    return error


def api_body():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        abort(400, description="Request body must be a JSON object.")
    return body


def api_admin_id():
    admin_id = session.get("admin_user_id")
    if not admin_id:
        return None
    admin = get_db().execute(
        "SELECT id FROM admin_users WHERE id=? AND is_active=1", (admin_id,)
    ).fetchone()
    return admin["id"] if admin else None


def api_require_admin():
    admin_id = api_admin_id()
    if admin_id is None:
        return jsonify({"error": "Unauthorized", "message": "Administrator sign-in is required."}), 401
    return None


def api_current_customer():
    user_id = session.get("user_id")
    if not user_id:
        return None
    return get_db().execute(
        """SELECT u.id AS user_id,u.email,u.display_name,c.id AS customer_id
           FROM users u JOIN customers c ON c.user_id=u.id
           WHERE u.id=? AND u.role='customer' AND u.is_active=1""",
        (user_id,),
    ).fetchone()


def api_product(product, detailed=False):
    result = {
        "id": product["id"],
        "slug": product["slug"],
        "name": product["name"],
        "brand": product.get("brand"),
        "brand_id": product.get("brand_id"),
        "model_number": product.get("model_number"),
        "sku": product.get("sku"),
        "category": {"name": product["category"], "slug": product["category_slug"]},
        "product_type": product["product_type"],
        "summary": product["summary"],
        "description": product["description"],
        "price": product["price"],
        "availability": product["availability"],
        "purchase_mode": product["purchase_mode"],
        "warranty": product["warranty"],
        "images": product["images"],
    }
    if detailed:
        for field in ("features", "applications", "specifications", "accessories", "documents", "faqs"):
            result[field] = product.get(field, [])
    return result


def get_or_create_brand(db, name):
    name = clean(name, 120)
    if not name:
        return None
    brand = db.execute("SELECT id FROM brands WHERE name=? COLLATE NOCASE", (name,)).fetchone()
    if brand:
        return brand["id"]
    base_slug = slugify(name)
    candidate = base_slug
    suffix = 2
    while db.execute("SELECT 1 FROM brands WHERE slug=?", (candidate,)).fetchone():
        candidate = f"{base_slug}-{suffix}"
        suffix += 1
    cursor = db.execute("INSERT INTO brands (name,slug) VALUES (?,?)", (name, candidate))
    return cursor.lastrowid


def get_cart_items():
    db = get_db()
    cart = get_active_cart()
    if cart is None:
        legacy_cart = session.pop("cart", {})
        if not isinstance(legacy_cart, dict):
            return {}
        valid_items = {
            slug: quantity
            for slug, quantity in legacy_cart.items()
            if isinstance(slug, str) and isinstance(quantity, int) and 1 <= quantity <= 100
        }
        if not valid_items:
            return {}
        cart = get_active_cart(create=True)
        persist_cart_items(valid_items, cart=cart, commit=False)
        legacy_coupon = session.pop("coupon_code", None)
        if isinstance(legacy_coupon, str):
            db.execute("UPDATE carts SET coupon_code=? WHERE id=?", (legacy_coupon, cart["id"]))
        db.commit()
    else:
        session.pop("cart", None)
    rows = db.execute(
        """SELECT p.slug,ci.quantity FROM cart_items ci
           JOIN products p ON p.id=ci.product_id WHERE ci.cart_id=?""",
        (cart["id"],),
    ).fetchall()
    return {row["slug"]: row["quantity"] for row in rows}


def get_active_cart(create=False, customer_id=None):
    db = get_db()
    customer_id = customer_id if customer_id is not None else session.get("customer_id")
    if customer_id:
        cart = db.execute("SELECT * FROM carts WHERE customer_id=?", (customer_id,)).fetchone()
    else:
        session_key = session.get("cart_session_key")
        cart = db.execute("SELECT * FROM carts WHERE session_key=?", (session_key,)).fetchone() if session_key else None
    if cart is not None or not create:
        return cart
    if customer_id:
        cursor = db.execute("INSERT INTO carts (customer_id) VALUES (?)", (customer_id,))
    else:
        session_key = secrets.token_urlsafe(32)
        cursor = db.execute("INSERT INTO carts (session_key) VALUES (?)", (session_key,))
        session["cart_session_key"] = session_key
    return db.execute("SELECT * FROM carts WHERE id=?", (cursor.lastrowid,)).fetchone()


def persist_cart_items(items, cart=None, commit=True):
    db = get_db()
    cart = cart or get_active_cart(create=bool(items))
    if cart is None:
        return
    db.execute("DELETE FROM cart_items WHERE cart_id=?", (cart["id"],))
    for slug, quantity in items.items():
        product = db.execute(
            "SELECT id FROM products WHERE slug=? AND is_published=1", (slug,)
        ).fetchone()
        if product is not None and isinstance(quantity, int) and 1 <= quantity <= 100:
            db.execute(
                "INSERT INTO cart_items (cart_id,product_id,quantity) VALUES (?,?,?)",
                (cart["id"], product["id"], quantity),
            )
    db.execute("UPDATE carts SET updated_at=CURRENT_TIMESTAMP WHERE id=?", (cart["id"],))
    if commit:
        db.commit()


def get_cart_coupon_code():
    cart = get_active_cart()
    if cart is not None:
        return cart["coupon_code"]
    legacy_code = session.pop("coupon_code", None)
    if isinstance(legacy_code, str):
        cart = get_active_cart(create=True)
        get_db().execute("UPDATE carts SET coupon_code=? WHERE id=?", (legacy_code, cart["id"]))
        get_db().commit()
        return legacy_code
    return None


def set_cart_coupon_code(code):
    cart = get_active_cart(create=bool(code))
    if cart is not None:
        get_db().execute(
            "UPDATE carts SET coupon_code=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (code, cart["id"]),
        )
        get_db().commit()


def clear_cart():
    cart = get_active_cart()
    if cart is not None:
        db = get_db()
        db.execute("DELETE FROM cart_items WHERE cart_id=?", (cart["id"],))
        db.execute("UPDATE carts SET coupon_code=NULL,updated_at=CURRENT_TIMESTAMP WHERE id=?", (cart["id"],))
        db.commit()
    session.pop("cart", None)
    session.pop("coupon_code", None)


def merge_cart_into_customer(customer_id):
    db = get_db()
    anonymous_items = get_cart_items()
    anonymous_key = session.get("cart_session_key")
    anonymous = db.execute("SELECT * FROM carts WHERE session_key=?", (anonymous_key,)).fetchone() if anonymous_key else None
    customer_cart = db.execute("SELECT * FROM carts WHERE customer_id=?", (customer_id,)).fetchone()
    if anonymous is None:
        session.pop("cart", None)
        session.pop("coupon_code", None)
        return
    if customer_cart is None:
        db.execute(
            "UPDATE carts SET customer_id=?,session_key=NULL,updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (customer_id, anonymous["id"]),
        )
        if not anonymous["coupon_code"] and session.get("coupon_code"):
            db.execute(
                "UPDATE carts SET coupon_code=? WHERE id=?",
                (session["coupon_code"], anonymous["id"]),
            )
    else:
        customer_items = {
            row["slug"]: row["quantity"]
            for row in db.execute(
                """SELECT p.slug,ci.quantity FROM cart_items ci
                   JOIN products p ON p.id=ci.product_id WHERE ci.cart_id=?""",
                (customer_cart["id"],),
            ).fetchall()
        }
        for slug, quantity in anonymous_items.items():
            customer_items[slug] = min(100, customer_items.get(slug, 0) + quantity)
        persist_cart_items(customer_items, cart=customer_cart, commit=False)
        if not customer_cart["coupon_code"] and anonymous["coupon_code"]:
            db.execute(
                "UPDATE carts SET coupon_code=? WHERE id=?",
                (anonymous["coupon_code"], customer_cart["id"]),
            )
        db.execute("DELETE FROM carts WHERE id=?", (anonymous["id"],))
    db.commit()
    session.pop("cart_session_key", None)
    session.pop("cart", None)
    session.pop("coupon_code", None)


def get_cart_products():
    products = []
    subtotal = 0
    for slug, quantity in get_cart_items().items():
        product = get_product_by_slug(slug)
        if product is None:
            products.append({"slug": slug, "unavailable": True, "quantity": quantity})
            continue
        product["quantity"] = quantity
        product["unavailable"] = (
            not product["purchase"]
            or product["price"] is None
            or product["availability"] in {"out_of_stock", "quote_only"}
        )
        product["line_total"] = (product["price"] or 0) * quantity
        if not product["unavailable"]:
            subtotal += product["line_total"]
        products.append(product)
    return products, subtotal


def clean(value, max_length=2000):
    return (value or "").strip()[:max_length]


def valid_contact(name, email, phone):
    return bool(name and re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) and phone)


@app.template_filter("inr")
def inr(amount):
    if amount is None:
        return "Request a quote"
    value = str(int(amount))
    if len(value) > 3:
        final_group, remaining = value[-3:], value[:-3]
        groups = []
        while remaining:
            groups.append(remaining[-2:])
            remaining = remaining[:-2]
        value = ",".join(reversed(groups)) + "," + final_group
    return f"₹{value}"


AVAILABILITY_LABELS = {
    "in_stock": "Available",
    "made_to_order": "Made to order",
    "quote_only": "Request availability",
    "out_of_stock": "Out of stock",
}


@app.template_filter("availability")
def availability_label(value):
    return AVAILABILITY_LABELS.get(value, "Availability to be confirmed")


def product_from_row(row, include_details=False):
    product = dict(row)
    product["purchase"] = product["purchase_mode"] in {"direct", "both"}
    product["quote"] = product["purchase_mode"] in {"quote", "both"}
    product["availability_label"] = availability_label(product["availability"])
    db = get_db()
    media = db.execute(
        "SELECT image_url,alt_text FROM product_media WHERE product_id = ? ORDER BY position,id",
        (product["id"],),
    ).fetchall()
    product["images"] = [dict(item) for item in media]
    product["image"] = product["images"][0]["image_url"] if product["images"] else ""
    product["image_alt"] = product["images"][0]["alt_text"] if product["images"] else f"Image unavailable for {product['name']}"
    if include_details:
        product["features"] = [
            row["content"] for row in db.execute(
                "SELECT content FROM product_features WHERE product_id = ? ORDER BY position,id", (product["id"],)
            ).fetchall()
        ]
        product["applications"] = [
            row["content"] for row in db.execute(
                "SELECT content FROM product_applications WHERE product_id = ? ORDER BY position,id", (product["id"],)
            ).fetchall()
        ]
        product["specifications"] = [
            dict(row) for row in db.execute(
                "SELECT label,value FROM product_specs WHERE product_id = ? ORDER BY position,id", (product["id"],)
            ).fetchall()
        ]
        product["accessories"] = [
            row["content"] for row in db.execute(
                "SELECT content FROM product_accessories WHERE product_id = ? ORDER BY position,id", (product["id"],)
            ).fetchall()
        ]
        product["documents"] = [
            dict(row) for row in db.execute(
                "SELECT title,url,document_type FROM product_documents WHERE product_id = ? ORDER BY position,id",
                (product["id"],),
            ).fetchall()
        ]
        product["faqs"] = [
            dict(row) for row in db.execute(
                "SELECT question,answer FROM product_faqs WHERE product_id = ? ORDER BY position,id", (product["id"],)
            ).fetchall()
        ]
    return product


def fetch_product_rows(where="", params=(), order_by="p.id", limit=None, offset=0):
    sql = """SELECT p.*, c.name AS category, c.slug AS category_slug
             FROM products p JOIN categories c ON c.id = p.category_id"""
    if where:
        sql += " WHERE " + where
    sql += " ORDER BY " + order_by
    if limit is not None:
        sql += " LIMIT ? OFFSET ?"
        params = tuple(params) + (limit, offset)
    rows = get_db().execute(sql, params).fetchall()
    return [product_from_row(row) for row in rows]


def fetch_catalog_categories():
    return [
        dict(row)
        for row in get_db().execute(
            """SELECT c.name,c.slug,COUNT(p.id) AS product_count,
               (SELECT pm.image_url FROM product_media pm
                JOIN products image_product ON image_product.id=pm.product_id
                WHERE image_product.category_id=c.id AND image_product.is_published=1
                ORDER BY image_product.id,pm.position LIMIT 1) AS image_url,
               (SELECT pm.alt_text FROM product_media pm
                JOIN products image_product ON image_product.id=pm.product_id
                WHERE image_product.category_id=c.id AND image_product.is_published=1
                ORDER BY image_product.id,pm.position LIMIT 1) AS image_alt
               FROM categories c JOIN products p ON p.category_id=c.id
               WHERE p.is_published=1 GROUP BY c.id
               ORDER BY CASE c.slug
                 WHEN 'dental-equipment' THEN 0
                 WHEN 'medical-equipments' THEN 1
                 WHEN 'vein-finder' THEN 2
                 WHEN 'oral-cancer-screening-equipment' THEN 3
                 ELSE 4 END,c.name COLLATE NOCASE"""
        ).fetchall()
    ]


def get_product_by_slug(slug, published=True, include_details=False):
    where = "p.slug = ?"
    if published:
        where += " AND p.is_published = 1"
    rows = fetch_product_rows(where, (slug,), limit=1)
    if not rows:
        return None
    product = rows[0]
    if include_details:
        row = get_db().execute(
            """SELECT p.*, c.name AS category, c.slug AS category_slug
               FROM products p JOIN categories c ON c.id = p.category_id WHERE p.id = ?""",
            (product["id"],),
        ).fetchone()
        product = product_from_row(row, include_details=True)
    return product


def product_image_for_slug(slug):
    product = get_product_by_slug(slug)
    if product and product.get("image"):
        return product["image"], product["image_alt"]
    fallback = fetch_product_rows("p.is_published=1", order_by="p.id", limit=1)
    if fallback:
        return fallback[0]["image"], fallback[0]["image_alt"]
    return "", "Technomax Corporation product image"


def service_pages_with_catalog_images():
    visual_products = {
        "installation": "cvein-vein-viewer",
        "maintenance": "dental-rvg-sensor-repairing",
        "repair": "dental-rvg-repair-service",
        "technical-support": "dental-rvg-sensor-repairing",
        "training": "cvein-vein-viewer",
        "warranty-support": "dental-rvg-repair-service",
    }
    pages = {}
    for service_type, page in SERVICE_PAGES.items():
        image, image_alt = product_image_for_slug(visual_products[service_type])
        pages[service_type] = {
            **page,
            "image": image,
            "image_alt": f"{image_alt} — product listing image",
        }
    return pages


@app.get("/")
def home():
    products = fetch_product_rows("p.is_published = 1", order_by="p.id", limit=6)
    home_faqs = get_db().execute(
        """SELECT title,body FROM website_content
           WHERE content_type='faq' AND is_published=1 ORDER BY position,id"""
    ).fetchall()
    if not home_faqs:
        home_faqs = TM_CORP["home_faqs"]
    testimonials = get_db().execute(
        """SELECT quote,author,organization,role FROM testimonials
           WHERE is_published=1 AND consent_verified=1 ORDER BY id DESC LIMIT 6"""
    ).fetchall()
    return render_template(
        "home.html",
        products=products,
        home_faqs=home_faqs,
        testimonials=testimonials,
        page_description=(
            "Explore dental and medical equipment, vein finders, RVG repair, and power "
            "products from Technomax Corporation, Pune."
        ),
        structured_data={
            "@context": "https://schema.org",
            "@graph": [
                {
                    "@type": "WebSite",
                    "name": TM_CORP["name"],
                    "url": absolute_site_url("/"),
                },
                {
                    "@type": "Organization",
                    "name": TM_CORP["name"],
                    "url": absolute_site_url("/"),
                    "logo": absolute_site_url(
                        url_for("static", filename="assets/technomax-logo.png")
                    ),
                    "telephone": TM_CORP["phone"],
                    "address": {
                        "@type": "PostalAddress",
                        "streetAddress": TM_CORP["address"],
                        "addressLocality": "Pune",
                        "addressRegion": "Maharashtra",
                        "postalCode": "411037",
                        "addressCountry": "IN",
                    },
                    "contactPoint": {
                        "@type": "ContactPoint",
                        "telephone": TM_CORP["phone"],
                        "contactType": "sales and product enquiries",
                        "areaServed": "IN",
                    },
                },
            ],
        },
        company=TM_CORP,
        catalog_categories=fetch_catalog_categories(),
    )


@app.get("/contact")
def contact():
    return render_template(
        "contact.html",
        page_description=(
            f"Contact {TM_CORP['name']} in Pune about products, quotations, installation, "
            "RVG repair, and technical support."
        ),
    )


COMPANY_PAGE_META = {
    "about": {
        "title": "About Technomax Corporation",
        "eyebrow": "COMPANY PROFILE",
        "heading": "Engineering, equipment<br>and <em>after-sales support.</em>",
        "intro": TM_CORP["company_intro"],
        "sections": TM_CORP["about"],
    },
    "infrastructure": {
        "title": "Infrastructure & Facilities",
        "eyebrow": "RESEARCH & DEVELOPMENT",
        "heading": "Built around<br><em>practical innovation.</em>",
        "intro": "Company-reported facilities and operating details from the Technomax Corporation profile.",
        "sections": TM_CORP["infrastructure"],
    },
    "quality": {
        "title": "Quality Assurance",
        "eyebrow": "QUALITY",
        "heading": "Quality checks<br>from <em>source to delivery.</em>",
        "intro": "The following quality approach is described on the Technomax Corporation source website.",
        "sections": TM_CORP["quality"],
    },
    "clientele": {
        "title": "Clientele & Reviews",
        "eyebrow": "CLIENTELE",
        "heading": "Long-standing<br><em>working relationships.</em>",
        "intro": "Client names and quotations below are reproduced from the public Technomax Corporation profile and review page.",
        "sections": [],
    },
    "gallery": {
        "title": "Product Gallery",
        "eyebrow": "PRODUCT PHOTOGRAPHY",
        "heading": "A closer look at<br><em>the collection.</em>",
        "intro": "Product images below are from Technomax Corporation's published product listings.",
        "sections": [],
    },
    "resources": {
        "title": "Company Resources",
        "eyebrow": "BROCHURES & MEDIA",
        "heading": "Company information<br>and <em>product resources.</em>",
        "intro": "Corporate brochure, presentation, company video, and original product listings published by Technomax Corporation.",
        "sections": [],
    },
}


def render_company_page(page_key):
    page = COMPANY_PAGE_META[page_key]
    hero_products = fetch_product_rows(
        "p.is_published=1", order_by="p.id", limit=1
    )
    return render_template(
        "company.html",
        company_page=page,
        page_key=page_key,
        company=TM_CORP,
        hero_product=hero_products[0] if hero_products else None,
        products=fetch_product_rows(
            "p.is_published=1", order_by="p.name COLLATE NOCASE"
        ) if page_key == "gallery" else [],
        catalog_categories=fetch_catalog_categories(),
        page_description=(page["intro"][:155]),
    )


@app.get("/about")
def about():
    return render_company_page("about")


@app.get("/infrastructure")
def infrastructure():
    return render_company_page("infrastructure")


@app.get("/quality")
def quality():
    return render_company_page("quality")


@app.get("/clientele")
def clientele():
    return render_company_page("clientele")


@app.get("/gallery")
def gallery():
    return render_company_page("gallery")


@app.get("/resources")
def resources():
    return render_company_page("resources")


SOURCE_PAGE_REDIRECTS = {
    "index": "/",
    "profile": "/about",
    "company-profile": "/about",
    "contact-us": "/contact",
    "contact": "/contact",
    "vein-finder-and-dental-equipment": "/products",
    "photos": "/gallery",
    "testimonial": "/clientele",
    "infrastructure": "/infrastructure",
    "quality": "/quality",
    "corporate-brochure": "/resources#brochure",
    "corporate-presentation": "/resources#presentation",
    "corporate-video": "/resources#video",
    "enquiry": "/contact",
    "vein-finder": "/products/category/vein-finder",
    "energy-saver": "/products/category/energy-saver",
    "dental-equipment": "/products/category/dental-equipment",
    "medical-equipments": "/products/category/medical-equipments",
    "medical-equipment": "/products/category/medical-equipments",
    "oral-cancer-screening-equipment": "/products/category/oral-cancer-screening-equipment",
    "energy-meter": "/products/category/energy-meter",
    "rvg-sensor": "/products/dental-rvg-repair-service",
    "timer-switch": "/products/category/timer-switch",
    "air-purifier": "/products/category/air-purifier",
    "automatic-voltage-protector": "/products/category/automatic-voltage-protector",
    "ultra-violet-air-sanitizer-instakil": "/products/category/ultra-violet-air-sanitizer",
    "battery-cooler": "/products/category/battery-cooling",
    "digital-home-ups": "/products/category/digital-home-ups",
    "programmable-digital-timer": "/products/category/programmable-digital-timer",
    "ionizers": "/products/category/ionizers",
}


@app.get("/<path:legacy_page>.html")
def tmcorp_source_page_redirect(legacy_page):
    target = SOURCE_PAGE_REDIRECTS.get(legacy_page)
    if target is None and get_product_by_slug(legacy_page):
        target = url_for("product_detail", slug=legacy_page)
    if target is None:
        abort(404)
    return redirect(target, code=301)


@app.get("/robots.txt")
def robots_txt():
    sitemap_url = absolute_site_url(url_for("sitemap_xml"))
    response = make_response(
        "User-agent: *\n"
        "Allow: /\n"
        "Disallow: /api/\n"
        f"Sitemap: {sitemap_url}\n"
    )
    response.headers["Content-Type"] = "text/plain; charset=utf-8"
    return response


@app.get("/sitemap.xml")
def sitemap_xml():
    db = get_db()
    sitemap = ElementTree.Element(
        "urlset", {"xmlns": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    )
    locations = [
        (url_for("home"), None),
        (url_for("catalog"), None),
        (url_for("services"), None),
        (url_for("contact"), None),
        (url_for("request_quote"), None),
        (url_for("about"), None),
        (url_for("infrastructure"), None),
        (url_for("quality"), None),
        (url_for("clientele"), None),
        (url_for("gallery"), None),
        (url_for("resources"), None),
    ]
    locations.extend(
        (url_for("catalog_category", category_slug=row["slug"]), None)
        for row in db.execute(
            """SELECT DISTINCT c.slug FROM categories c
               JOIN products p ON p.category_id=c.id AND p.is_published=1
               ORDER BY c.slug"""
        )
    )
    locations.extend(
        (url_for("product_detail", slug=row["slug"]), row["updated_at"])
        for row in db.execute(
            "SELECT slug,updated_at FROM products WHERE is_published=1 ORDER BY slug"
        )
    )
    locations.extend(
        (url_for("service_page", service_type=service_type), None)
        for service_type in SERVICE_TYPES
    )
    for path, last_modified in locations:
        url_element = ElementTree.SubElement(sitemap, "url")
        ElementTree.SubElement(url_element, "loc").text = absolute_site_url(path)
        if last_modified:
            ElementTree.SubElement(url_element, "lastmod").text = last_modified[:10]
    response = make_response(
        ElementTree.tostring(sitemap, encoding="utf-8", xml_declaration=True)
    )
    response.headers["Content-Type"] = "application/xml; charset=utf-8"
    return response


@app.get("/account")
def account():
    customer_id = session.get("customer_id")
    customer = get_db().execute(
        """SELECT c.id,c.name,c.email,u.id AS user_id FROM customers c
           JOIN users u ON u.id=c.user_id
           WHERE c.id=? AND u.is_active=1 AND u.role='customer'""",
        (customer_id,),
    ).fetchone() if customer_id else None
    if customer_id and customer is None:
        session.pop("customer_id", None)
        session.pop("user_id", None)
    elif customer:
        session["user_id"] = customer["user_id"]
    orders = []
    if customer:
        orders = get_db().execute(
            """SELECT id,order_number,status,payment_status,total_amount,currency,created_at
               FROM orders WHERE customer_id = ? ORDER BY id DESC LIMIT 100""",
            (customer["id"],),
        ).fetchall()
    return render_template("customer_account.html", customer=customer, orders=orders)


@app.post("/account")
def account_submit():
    action = request.form.get("action")
    name = clean(request.form.get("name"), 160)
    email = clean(request.form.get("email"), 160).lower()
    password = request.form.get("password", "")
    next_page = url_for("checkout") if request.form.get("next") == "checkout" else url_for("account")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        flash("Enter a valid email address.", "error")
        return redirect(url_for("account", next="checkout" if next_page != url_for("account") else None))
    db = get_db()
    if action == "register":
        if not name or len(password) < 12 or len(password) > 256:
            flash("Use your name and a password between 12 and 256 characters.", "error")
        elif db.execute("SELECT 1 FROM users WHERE email = ? COLLATE NOCASE", (email,)).fetchone():
            flash("An account already uses that email. Sign in instead.", "error")
        else:
            password_hash = generate_password_hash(password)
            user_cursor = db.execute(
                "INSERT INTO users (email,password_hash,display_name,role) VALUES (?,?,?,'customer')",
                (email, password_hash, name),
            )
            cursor = db.execute(
                "INSERT INTO customers (name,email,password_hash,user_id) VALUES (?,?,?,?)",
                (name, email, password_hash, user_cursor.lastrowid),
            )
            db.commit()
            establish_customer_session(cursor.lastrowid, user_cursor.lastrowid)
            flash("Your customer account is ready.", "success")
            return redirect(next_page)
    elif action == "login":
        user = db.execute(
            """SELECT id,password_hash,is_active FROM users
               WHERE email = ? COLLATE NOCASE AND role='customer'""",
            (email,),
        ).fetchone()
        customer = db.execute(
            "SELECT id FROM customers WHERE user_id = ?", (user["id"],)
        ).fetchone() if user else None
        if (
            user is None
            or not user["is_active"]
            or customer is None
            or not check_password_hash(user["password_hash"], password)
        ):
            flash("The email or password was not accepted.", "error")
        else:
            db.execute("UPDATE users SET last_login_at=CURRENT_TIMESTAMP WHERE id=?", (user["id"],))
            db.commit()
            establish_customer_session(customer["id"], user["id"])
            flash("You are signed in.", "success")
            return redirect(next_page)
    else:
        abort(400, description="Choose sign in or create account.")
    return redirect(url_for("account", next="checkout" if next_page != url_for("account") else None))


def establish_customer_session(customer_id, user_id):
    merge_cart_into_customer(customer_id)
    quote_items = session.get("quote_cart", {})
    session.clear()
    if isinstance(quote_items, dict):
        session["quote_cart"] = quote_items
    session["customer_id"] = customer_id
    session["user_id"] = user_id
    session["csrf_token"] = secrets.token_urlsafe(32)


@app.post("/account/logout")
def account_logout():
    session.pop("customer_id", None)
    session.pop("user_id", None)
    return redirect(url_for("account"))


@app.get("/cart")
def cart():
    products, subtotal = get_cart_products()
    pricing_error = None
    totals = None
    coupon_code = get_cart_coupon_code()
    if products and not any(product.get("unavailable") for product in products):
        try:
            totals = calculate_order_totals(subtotal, coupon_code)
        except StoreConfigurationError as error:
            logger.error("Store pricing configuration is invalid: %s", error)
            pricing_error = "Checkout pricing is temporarily unavailable. Please try again later."
        except ValueError:
            set_cart_coupon_code(None)
            coupon_code = None
            flash("The applied coupon is no longer valid and has been removed.", "error")
            try:
                totals = calculate_order_totals(subtotal)
            except StoreConfigurationError as error:
                logger.error("Store pricing configuration is invalid: %s", error)
                pricing_error = "Checkout pricing is temporarily unavailable. Please try again later."
        except StoreConfigurationError as error:
            logger.error("Store pricing configuration is invalid: %s", error)
            pricing_error = "Checkout pricing is temporarily unavailable. Please try again later."
    return render_template(
        "cart.html",
        products=products,
        total=subtotal,
        totals=totals,
        coupon_code=coupon_code,
        pricing_error=pricing_error,
    )


@app.post("/cart/add/<slug>")
def add_to_cart(slug):
    product = get_product_by_slug(slug)
    if product is None:
        abort(404)
    if (
        not product["purchase"]
        or product["price"] is None
        or product["availability"] in {"out_of_stock", "quote_only"}
    ):
        flash("This product is quote-only. Submit a quotation request to confirm current availability and pricing.", "error")
        return redirect(url_for("product_detail", slug=slug))
    try:
        quantity = int(request.form.get("quantity", "1"))
    except ValueError:
        abort(400, description="Quantity must be a whole number.")
    if not 1 <= quantity <= 100:
        abort(400, description="Quantity must be between 1 and 100.")
    cart_items = get_cart_items()
    if cart_items.get(slug, 0) + quantity > 100:
        flash("A maximum of 100 units per product can be placed in the cart.", "error")
        return redirect(url_for("cart"))
    cart_items[slug] = cart_items.get(slug, 0) + quantity
    persist_cart_items(cart_items)
    flash(f"{product['name']} added to your cart.", "success")
    return redirect(url_for("cart"))


@app.post("/cart/update/<slug>")
def update_cart(slug):
    cart_items = get_cart_items()
    if slug not in cart_items:
        abort(404)
    action = request.form.get("action")
    if action == "remove":
        cart_items.pop(slug)
    elif action == "update":
        try:
            quantity = int(request.form.get("quantity", ""))
        except ValueError:
            abort(400, description="Quantity must be a whole number.")
        if not 1 <= quantity <= 100:
            abort(400, description="Quantity must be between 1 and 100.")
        cart_items[slug] = quantity
    else:
        abort(400)
    persist_cart_items(cart_items)
    return redirect(url_for("cart"))


@app.post("/cart/coupon")
def apply_coupon():
    code = clean(request.form.get("code"), 40).upper()
    if request.form.get("action") == "remove":
        set_cart_coupon_code(None)
        flash("Coupon removed.", "success")
        return redirect(url_for("cart"))
    _, subtotal = get_cart_products()
    if not code or resolve_coupon(code, subtotal) is None:
        flash("That coupon is invalid, inactive, below its minimum spend, or fully redeemed.", "error")
    else:
        set_cart_coupon_code(code)
        flash("Coupon applied.", "success")
    return redirect(url_for("cart"))


@app.get("/products")
def catalog():
    return catalog_listing()


@app.get("/products/category/<category_slug>")
def catalog_category(category_slug):
    return catalog_listing(category_slug)


def catalog_listing(category_slug=None):
    db = get_db()
    filters = {
        "category": clean(category_slug or request.args.get("category"), 80),
        "brand": clean(request.args.get("brand"), 120),
        "availability": clean(request.args.get("availability"), 30),
        "product_type": clean(request.args.get("product_type"), 80),
        "purchase_mode": clean(request.args.get("purchase_mode"), 20),
        "q": clean(request.args.get("q"), 100),
        "min_price": clean(request.args.get("min_price"), 20),
        "max_price": clean(request.args.get("max_price"), 20),
    }
    query = filters["q"].casefold()
    selected_category_row = db.execute(
        "SELECT name,slug FROM categories WHERE slug=?", (filters["category"],)
    ).fetchone() if filters["category"] else None
    selected_category = (
        {
            **dict(selected_category_row),
            **TM_CORP_CATEGORY_COPY.get(filters["category"], {}),
            "source_url": TM_CORP_SOURCE_URLS.get(filters["category"], ""),
        }
        if selected_category_row else None
    )
    if category_slug and selected_category is None:
        abort(404)
    where = ["p.is_published = 1"]
    params = []
    if filters["category"]:
        where.append("c.slug = ?")
        params.append(filters["category"])
    if filters["brand"] == "unbranded":
        where.append("(p.brand IS NULL OR p.brand = '')")
    elif filters["brand"]:
        where.append("p.brand = ?")
        params.append(filters["brand"])
    if filters["availability"] in AVAILABILITY_LABELS:
        where.append("p.availability = ?")
        params.append(filters["availability"])
    elif filters["availability"]:
        abort(400, description="Unknown availability filter.")
    if filters["product_type"]:
        where.append("p.product_type = ?")
        params.append(filters["product_type"])
    if filters["purchase_mode"] in {"direct", "quote", "both"}:
        where.append("p.purchase_mode = ?")
        params.append(filters["purchase_mode"])
    elif filters["purchase_mode"]:
        abort(400, description="Unknown purchase type filter.")
    for filter_name, comparator in (("min_price", ">="), ("max_price", "<=")):
        if filters[filter_name]:
            try:
                amount = int(filters[filter_name])
            except ValueError:
                abort(400, description="Price filters must be whole numbers.")
            if amount < 0:
                abort(400, description="Price filters cannot be negative.")
            where.append(f"p.price {comparator} ?")
            params.append(amount)
    if query:
        search_pattern = f"%{query}%"
        where.append(
            "(lower(p.name) LIKE ? OR lower(p.summary) LIKE ? OR lower(p.description) LIKE ? "
            "OR lower(coalesce(p.brand,'')) LIKE ? OR lower(coalesce(p.model_number,'')) LIKE ? "
            "OR lower(coalesce(p.sku,'')) LIKE ? OR lower(p.product_type) LIKE ? OR lower(c.name) LIKE ?)"
        )
        params.extend([search_pattern] * 8)

    sort_options = {
        "featured": "p.id",
        "name_asc": "p.name COLLATE NOCASE",
        "price_asc": "p.price IS NULL, p.price",
        "price_desc": "p.price IS NULL, p.price DESC",
        "newest": "p.created_at DESC, p.id DESC",
    }
    sort = clean(request.args.get("sort"), 20) or "featured"
    if sort not in sort_options:
        abort(400, description="Unknown catalog sort order.")
    try:
        page = int(request.args.get("page", "1"))
    except ValueError:
        abort(400, description="Page must be a whole number.")
    if page < 1:
        abort(400, description="Page must be greater than zero.")

    where_sql = " AND ".join(where)
    total = db.execute(
        "SELECT COUNT(*) FROM products p JOIN categories c ON c.id = p.category_id WHERE " + where_sql,
        params,
    ).fetchone()[0]
    catalog_total_count = db.execute(
        "SELECT COUNT(*) FROM products WHERE is_published=1"
    ).fetchone()[0]
    per_page = 9
    pages = max(1, (total + per_page - 1) // per_page)
    if page > pages:
        return redirect(url_for("catalog", **{**filters, "sort": sort, "view": request.args.get("view", "grid"), "page": pages}))
    products = fetch_product_rows(
        where_sql,
        params,
        order_by=sort_options[sort] + (", p.id" if sort in {"name_asc", "price_asc", "price_desc"} else ""),
        limit=per_page,
        offset=(page - 1) * per_page,
    )
    categories = db.execute("SELECT name,slug FROM categories ORDER BY name").fetchall()
    brands = db.execute(
        "SELECT DISTINCT brand FROM products WHERE is_published = 1 AND brand IS NOT NULL AND brand != '' ORDER BY brand COLLATE NOCASE"
    ).fetchall()
    product_types = db.execute(
        "SELECT DISTINCT product_type FROM products WHERE is_published = 1 ORDER BY product_type COLLATE NOCASE"
    ).fetchall()
    unbranded_count = db.execute(
        "SELECT COUNT(*) FROM products WHERE is_published = 1 AND (brand IS NULL OR brand = '')"
    ).fetchone()[0]
    filters["sort"] = sort
    filters["view"] = clean(request.args.get("view"), 10) if request.args.get("view") in {"grid", "list"} else "grid"
    breadcrumb_items = [("Home", url_for("home")), ("Equipment", url_for("catalog"))]
    if selected_category:
        breadcrumb_items.append((selected_category["name"], url_for(
            "catalog_category", category_slug=selected_category["slug"]
        )))
    canonical_path = (
        url_for("catalog_category", category_slug=selected_category["slug"])
        if selected_category else url_for("catalog")
    )
    page_description = (
        f"Browse {selected_category['name']} products listed by Technomax Corporation. "
        f"{selected_category.get('intro', '')} "
        "Confirm current specifications, availability, and pricing with the team."
        if selected_category else
        "Browse Technomax Corporation's published dental, medical, energy-saving, air treatment, "
        "and power-backup products."
    )
    return render_template(
        "products.html",
        products=products,
        categories=categories,
        brands=brands,
        product_types=product_types,
        availability_options=AVAILABILITY_LABELS,
        unbranded_count=unbranded_count,
        filters=filters,
        result_count=total,
        catalog_total_count=catalog_total_count,
        page=page,
        pages=pages,
        selected_category=selected_category,
        page_description=page_description,
        seo_canonical_url=absolute_site_url(canonical_path),
        structured_data=breadcrumb_structured_data(breadcrumb_items),
    )


@app.get("/products/<slug>")
def product_detail(slug):
    product = get_product_by_slug(slug, include_details=True)
    if product is None:
        abort(404)
    related_rows = fetch_product_rows(
        "p.is_published = 1 AND p.category_id = ? AND p.id != ?",
        (product["category_id"], product["id"]),
        limit=3,
    )
    product_schema = {
        "@type": "Product",
        "name": product["name"],
        "description": product["summary"],
        "category": product["category"],
        "url": absolute_site_url(url_for("product_detail", slug=product["slug"])),
    }
    if product["images"]:
        product_schema["image"] = [image["image_url"] for image in product["images"]]
    if product["sku"]:
        product_schema["sku"] = product["sku"]
    if product["brand"]:
        product_schema["brand"] = {"@type": "Brand", "name": product["brand"]}
    if store_is_live() and product["purchase"] and product["price"] is not None:
        availability = {
            "in_stock": "https://schema.org/InStock",
            "made_to_order": "https://schema.org/PreOrder",
        }.get(product["availability"], "https://schema.org/LimitedAvailability")
        product_schema["offers"] = {
            "@type": "Offer",
            "price": str(product["price"]),
            "priceCurrency": "INR",
            "availability": availability,
            "url": product_schema["url"],
        }
    breadcrumb_schema = breadcrumb_structured_data([
        ("Home", url_for("home")),
        ("Equipment", url_for("catalog")),
        (product["category"], url_for("catalog_category", category_slug=product["category_slug"])),
        (product["name"], url_for("product_detail", slug=product["slug"])),
    ])
    structured_data = {
        "@context": "https://schema.org",
        "@graph": [
            product_schema,
            {key: value for key, value in breadcrumb_schema.items() if key != "@context"},
        ],
    }
    page_description = " ".join(product["summary"].split())[:160]
    return render_template(
        "product.html",
        product=product,
        related_products=related_rows,
        page_description=page_description,
        seo_canonical_url=absolute_site_url(url_for("product_detail", slug=product["slug"])),
        structured_data=structured_data,
    )


@app.route("/request-quote", methods=["GET", "POST"])
def request_quote():
    db = get_db()
    products = db.execute(
        """SELECT slug,name,model_number FROM products
           WHERE is_published = 1 AND purchase_mode IN ('quote','both')
           ORDER BY name COLLATE NOCASE"""
    ).fetchall()
    request_items = []
    if request.method == "POST":
        name = clean(request.form.get("name"), 160)
        email = clean(request.form.get("email"), 160)
        phone = clean(request.form.get("phone"), 40)
        organisation = clean(request.form.get("organisation"), 160)
        city = clean(request.form.get("city"), 100)
        state = clean(request.form.get("state"), 100)
        preferred_contact = clean(request.form.get("preferred_contact"), 20) or "Email"
        message = clean(request.form.get("message"), 2000)
        item_slugs = request.form.getlist("item_slug")
        item_models = request.form.getlist("item_model")
        item_quantities = request.form.getlist("item_quantity")
        other_product_name = clean(request.form.get("other_product"), 160)
        errors = []
        quote_items = []

        if len(item_slugs) != len(item_models) or len(item_slugs) != len(item_quantities):
            errors.append("Product selections were incomplete. Please review them and try again.")
        elif len(item_slugs) > 20:
            errors.append("A quote request can include up to 20 products.")
        else:
            seen_products = set()
            for index, slug in enumerate(item_slugs):
                product = find_quotable_product(slug)
                try:
                    quantity = int(item_quantities[index])
                except ValueError:
                    quantity = 0
                model = clean(item_models[index], 80)
                if product is None or not 1 <= quantity <= 500:
                    errors.append("Check each selected product and enter a quantity from 1 to 500.")
                    continue
                if slug in seen_products:
                    errors.append("Each product can only be listed once; combine its quantity in that row.")
                    continue
                seen_products.add(slug)
                quote_items.append(
                    {
                        "product_id": product["id"],
                        "slug": product["slug"],
                        "name": product["name"],
                        "model": model or product["model_number"] or "",
                        "quantity": quantity,
                    }
                )

        additional_slug = clean(request.form.get("product_slug"), 120)
        legacy_product = clean(request.form.get("product"), 120)
        if additional_slug and other_product_name:
            errors.append("Choose a listed product or enter an unlisted product, not both.")
        elif additional_slug:
            additional_product = find_quotable_product(additional_slug)
            try:
                additional_quantity = int(request.form.get("quantity", "1"))
            except ValueError:
                additional_quantity = 0
            if additional_product is None or not 1 <= additional_quantity <= 500:
                errors.append("Choose a valid product and enter a quantity from 1 to 500.")
            elif additional_slug in {item["slug"] for item in quote_items}:
                errors.append("Each product can only be listed once; combine its quantity in that row.")
            else:
                quote_items.append(
                    {
                        "product_id": additional_product["id"],
                        "slug": additional_product["slug"],
                        "name": additional_product["name"],
                        "model": clean(request.form.get("model"), 80) or additional_product["model_number"] or "",
                        "quantity": additional_quantity,
                    }
                )
        elif other_product_name:
            try:
                other_quantity = int(request.form.get("quantity", "1"))
            except ValueError:
                other_quantity = 0
            if not 1 <= other_quantity <= 500:
                errors.append("Enter a quantity from 1 to 500.")
            else:
                quote_items.append(
                    {
                        "product_id": None,
                        "slug": "",
                        "name": other_product_name,
                        "model": clean(request.form.get("model"), 80),
                        "quantity": other_quantity,
                    }
                )
        elif not item_slugs and legacy_product:
            old_product = find_quotable_product(legacy_product)
            try:
                old_quantity = int(request.form.get("quantity", "1"))
            except ValueError:
                old_quantity = 0
            if old_product is None or not 1 <= old_quantity <= 500:
                errors.append("Choose a valid product and enter a quantity from 1 to 500.")
            else:
                quote_items.append(
                    {
                        "product_id": old_product["id"],
                        "slug": old_product["slug"],
                        "name": old_product["name"],
                        "model": clean(request.form.get("model"), 80) or old_product["model_number"] or "",
                        "quantity": old_quantity,
                    }
                )

        if len(quote_items) > 20:
            errors.append("A quote request can include up to 20 products.")
        if not valid_contact(name, email, phone) or not re.fullmatch(r"[+()\d .-]{6,40}", phone):
            errors.append("Enter a valid name, email address, and phone number.")
        if preferred_contact not in PREFERRED_CONTACT_METHODS:
            errors.append("Choose a preferred contact method.")
        if not quote_items and not message:
            errors.append("Describe what equipment or solution you are looking for.")

        if errors:
            for error in dict.fromkeys(errors):
                flash(error, "error")
            request_items = quote_form_items_from_request()
        else:
            enquiry_id = generate_enquiry_id()
            product_summary = ", ".join(item["name"] for item in quote_items) or "General enquiry"
            quantity_total = sum(item["quantity"] for item in quote_items) or 1
            customer = db.execute(
                """SELECT c.id FROM customers c JOIN users u ON u.id=c.user_id
                   WHERE c.id=? AND u.is_active=1""",
                (session.get("customer_id"),),
            ).fetchone() if session.get("customer_id") else None
            cursor = db.execute(
                """INSERT INTO quotes
                   (enquiry_id,name,email,phone,organisation,city,state,preferred_contact,
                    product,quantity,message,status,customer_id)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,'New',?)""",
                (
                    enquiry_id,
                    name,
                    email,
                    phone,
                    organisation,
                    city,
                    state,
                    preferred_contact,
                    product_summary,
                    quantity_total,
                    message,
                    customer["id"] if customer else None,
                ),
            )
            quote_id = cursor.lastrowid
            db.executemany(
                """INSERT INTO quote_items
                   (quote_id,product_id,product_name,model_number,quantity,position)
                   VALUES (?,?,?,?,?,?)""",
                [
                    (quote_id, item["product_id"], item["name"], item["model"], item["quantity"], position)
                    for position, item in enumerate(quote_items)
                ],
            )
            db.execute(
                """INSERT INTO quote_history (quote_id,event_type,details,to_status)
                   VALUES (?,'Submitted','Enquiry received through the website.','New')""",
                (quote_id,),
            )
            db.commit()
            session.pop("quote_cart", None)
            quote_record = {
                "enquiry_id": enquiry_id,
                "name": name,
                "email": email,
                "phone": phone,
                "organisation": organisation,
                "city": city,
                "state": state,
                "preferred_contact": preferred_contact,
                "message": message,
            }
            try:
                session["quote_email_status"] = (
                    "sent" if send_quote_notifications(quote_record, quote_items) else "not_configured"
                )
            except (OSError, smtplib.SMTPException, ValueError):
                logger.exception("Quote notification delivery failed for %s", enquiry_id)
                session["quote_email_status"] = "failed"
                flash(
                    f"Your enquiry was saved, but email delivery failed. Keep this reference: {enquiry_id}.",
                    "error",
                )
            return redirect(url_for("quote_confirmation", enquiry_id=enquiry_id))
    else:
        quote_cart = session.get("quote_cart", {})
        if isinstance(quote_cart, dict):
            for slug, saved_item in quote_cart.items():
                product = find_quotable_product(slug)
                if product is not None and isinstance(saved_item, dict):
                    request_items.append(
                        {
                            "slug": product["slug"],
                            "name": product["name"],
                            "model": clean(saved_item.get("model"), 80) or product["model_number"] or "",
                            "quantity": saved_item.get("quantity", 1),
                        }
                    )
        requested_product = clean(request.args.get("product"), 120)
        if requested_product:
            product = find_quotable_product(requested_product)
            if product is not None and all(item["slug"] != product["slug"] for item in request_items):
                request_items.append(
                    {
                        "slug": product["slug"],
                        "name": product["name"],
                        "model": product["model_number"] or "",
                        "quantity": 1,
                    }
                )
    return render_template(
        "request.html",
        products=products,
        request_items=request_items,
        form_data=request.form if request.method == "POST" else {},
        preferred_contact_methods=PREFERRED_CONTACT_METHODS,
        page_description=(
            "Request a dental or medical equipment quote. Share your practice needs, "
            "product selections, quantity, and preferred contact method."
        ),
    )


def find_quotable_product(identifier):
    if not identifier:
        return None
    row = get_db().execute(
        """SELECT p.id,p.slug,p.name,p.model_number FROM products p
           WHERE p.is_published = 1 AND p.purchase_mode IN ('quote','both')
             AND (p.slug = ? OR p.name = ? COLLATE NOCASE)
           LIMIT 1""",
        (identifier, identifier),
    ).fetchone()
    return dict(row) if row else None


def quote_form_items_from_request():
    slugs = request.form.getlist("item_slug")
    models = request.form.getlist("item_model")
    quantities = request.form.getlist("item_quantity")
    items = []
    for index, slug in enumerate(slugs):
        product = find_quotable_product(slug)
        if product is None or index >= len(models) or index >= len(quantities):
            continue
        items.append(
            {
                "slug": product["slug"],
                "name": product["name"],
                "model": clean(models[index], 80),
                "quantity": clean(quantities[index], 3),
            }
        )
    return items


def send_quote_notifications(quote, items):
    host = os.environ.get("SMTP_HOST", "").strip()
    sender = os.environ.get("SMTP_FROM", "").strip()
    admin_recipient = os.environ.get("ADMIN_NOTIFICATION_EMAIL", "").strip()
    if not host or not sender or not admin_recipient:
        return False
    try:
        port = int(os.environ.get("SMTP_PORT", "587"))
    except ValueError as error:
        raise ValueError("SMTP_PORT must be a valid port number.") from error
    item_lines = [
        f"- {item['name']} | Model: {item['model'] or 'Not specified'} | Quantity: {item['quantity']}"
        for item in items
    ] or ["- General equipment enquiry; no specific products selected."]
    item_summary = "\n".join(item_lines)
    common_details = (
        f"Enquiry ID: {quote['enquiry_id']}\n"
        f"Name: {quote['name']}\n"
        f"Company / clinic: {quote['organisation'] or 'Not provided'}\n"
        f"Email: {quote['email']}\n"
        f"Phone: {quote['phone']}\n"
        f"City / state: {quote['city'] or 'Not provided'} / {quote['state'] or 'Not provided'}\n"
        f"Preferred contact: {quote['preferred_contact']}\n"
        f"Products:\n{item_summary}\n"
        f"Message: {quote['message'] or 'No additional message'}\n"
    )
    customer_message = EmailMessage()
    customer_message["Subject"] = f"Quote request received — {quote['enquiry_id']}"
    customer_message["From"] = sender
    customer_message["To"] = quote["email"]
    customer_message.set_content(
        f"Hello {quote['name']},\n\n"
        f"We have received your quote request. Your reference is {quote['enquiry_id']}.\n\n"
        f"{item_summary}\n\nOur team will follow up using your preferred contact method.\n"
    )
    admin_message = EmailMessage()
    admin_message["Subject"] = f"New quote enquiry — {quote['enquiry_id']}"
    admin_message["From"] = sender
    admin_message["To"] = admin_recipient
    admin_message.set_content(common_details)
    with smtplib.SMTP(host, port, timeout=15) as smtp:
        if os.environ.get("SMTP_USE_TLS", "1") == "1":
            smtp.starttls()
        username = os.environ.get("SMTP_USERNAME", "")
        password = os.environ.get("SMTP_PASSWORD", "")
        if username:
            smtp.login(username, password)
        smtp.send_message(customer_message)
        smtp.send_message(admin_message)
    return True


@app.get("/request-quote/confirmation/<enquiry_id>")
def quote_confirmation(enquiry_id):
    quote = get_db().execute(
        "SELECT enquiry_id FROM quotes WHERE enquiry_id = ?",
        (clean(enquiry_id, 64),),
    ).fetchone()
    if quote is None:
        abort(404)
    email_status = session.pop("quote_email_status", "not_configured")
    return render_template(
        "quote_success.html",
        enquiry_id=quote["enquiry_id"],
        email_status=email_status,
    )


@app.post("/quote-cart/add/<slug>")
def add_to_quote_cart(slug):
    product = find_quotable_product(slug)
    if product is None:
        abort(404)
    try:
        quantity = int(request.form.get("quantity", "1"))
    except ValueError:
        abort(400, description="Quantity must be a whole number.")
    if not 1 <= quantity <= 500:
        abort(400, description="Quantity must be between 1 and 500.")
    quote_cart = dict(session.get("quote_cart", {}))
    if slug not in quote_cart and len(quote_cart) >= 20:
        flash("Your quote list can contain up to 20 products.", "error")
        return redirect(url_for("quote_cart"))
    current = quote_cart.get(slug, {})
    existing_quantity = current.get("quantity", 0) if isinstance(current, dict) else 0
    if existing_quantity + quantity > 500:
        flash("The quote-list quantity cannot exceed 500 for a product.", "error")
        return redirect(url_for("quote_cart"))
    quote_cart[slug] = {
        "quantity": existing_quantity + quantity,
        "model": clean(request.form.get("model"), 80) or product["model_number"] or "",
    }
    session["quote_cart"] = quote_cart
    flash(f"{product['name']} added to your quote list.", "success")
    return redirect(url_for("quote_cart"))


@app.route("/quote-cart", methods=["GET", "POST"])
def quote_cart():
    if request.method == "POST":
        slug = clean(request.form.get("slug"), 120)
        quote_cart_items = dict(session.get("quote_cart", {}))
        if slug not in quote_cart_items:
            abort(404)
        action = request.form.get("action")
        if action == "remove":
            quote_cart_items.pop(slug)
        elif action == "update":
            try:
                quantity = int(request.form.get("quantity", ""))
            except ValueError:
                abort(400, description="Quantity must be a whole number.")
            if not 1 <= quantity <= 500:
                abort(400, description="Quantity must be between 1 and 500.")
            quote_cart_items[slug] = {
                "quantity": quantity,
                "model": clean(request.form.get("model"), 80),
            }
        else:
            abort(400)
        session["quote_cart"] = quote_cart_items
        return redirect(url_for("quote_cart"))

    items = []
    quote_cart_items = session.get("quote_cart", {})
    if isinstance(quote_cart_items, dict):
        for slug, saved_item in quote_cart_items.items():
            product = find_quotable_product(slug)
            if product is None:
                items.append({"slug": slug, "name": slug, "unavailable": True})
            else:
                items.append(
                    {
                        **product,
                        "model": clean(saved_item.get("model"), 80) if isinstance(saved_item, dict) else "",
                        "quantity": saved_item.get("quantity", 1) if isinstance(saved_item, dict) else 1,
                        "unavailable": False,
                    }
                )
    return render_template("quote_cart.html", items=items)


@app.post("/quote-cart/clear")
def clear_quote_cart():
    session.pop("quote_cart", None)
    return redirect(url_for("quote_cart"))


def read_service_attachment():
    upload = request.files.get("attachment")
    if upload is None or not upload.filename:
        return None
    filename = secure_filename(upload.filename)
    extension = Path(filename).suffix.casefold()
    content = upload.stream.read(MAX_SERVICE_ATTACHMENT_BYTES + 1)
    if len(content) > MAX_SERVICE_ATTACHMENT_BYTES:
        raise ValueError("The attachment must be 8 MB or smaller.")
    if not filename or not content:
        raise ValueError("Choose a non-empty image or PDF attachment.")
    valid_signatures = {
        ".jpg": content.startswith(b"\xff\xd8\xff"),
        ".jpeg": content.startswith(b"\xff\xd8\xff"),
        ".png": content.startswith(b"\x89PNG\r\n\x1a\n"),
        ".webp": len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP",
        ".pdf": content.startswith(b"%PDF-"),
    }
    if extension not in valid_signatures or not valid_signatures[extension]:
        raise ValueError("Attach a valid JPEG, PNG, WebP image, or PDF document.")
    return filename, extension, content


def save_service_ticket(service_type, legacy_compat=False):
    name = clean(request.form.get("name"), 160)
    clinic_name = clean(request.form.get("clinic_name"), 160)
    email = clean(request.form.get("email"), 160).lower()
    phone = clean(request.form.get("phone"), 40)
    location = clean(request.form.get("location"), 300)
    if legacy_compat:
        clinic_name = clinic_name or location or "Not provided"
        equipment = clean(request.form.get("equipment"), 200)
        description = clean(request.form.get("issue"))
        equipment_category = "Other"
        brand = clean(request.form.get("brand"), 120)
        model_number = clean(request.form.get("model_number"), 100)
        serial_number = clean(request.form.get("serial_number"), 120)
        purchase_date = ""
        preferred_method = "Either"
        issue_type = "Technical issue"
        priority = "Normal"
    else:
        equipment_category = clean(request.form.get("equipment_category"), 80)
        brand = clean(request.form.get("brand"), 120)
        model_number = clean(request.form.get("model_number"), 100)
        serial_number = clean(request.form.get("serial_number"), 120)
        purchase_date = clean(request.form.get("purchase_date"), 10)
        preferred_method = clean(request.form.get("preferred_method"), 40)
        description = clean(request.form.get("description"))
        issue_type = clean(request.form.get("issue_type"), 60)
        priority = clean(request.form.get("priority"), 20) or "Normal"
        equipment = " · ".join(
            value for value in (equipment_category, brand, model_number) if value
        )
    location = location or clinic_name
    if (
        not valid_contact(name, email, phone)
        or not 7 <= len(re.sub(r"\D", "", phone)) <= 15
        or not clinic_name
        or not location
        or len(description) < 8
    ):
        flash("Provide a valid name, email, phone, clinic, location, and an issue or service description.", "error")
        return None
    if not legacy_compat:
        if equipment_category not in SERVICE_CATEGORIES or preferred_method not in SERVICE_METHODS:
            flash("Choose a valid equipment category and preferred service method.", "error")
            return None
        if service_type == "technical-support" and (
            issue_type not in SUPPORT_ISSUE_TYPES or priority not in SUPPORT_PRIORITIES
        ):
            flash("Choose a valid technical issue type and priority.", "error")
            return None
        if service_type in {"repair", "technical-support"} and (not brand or not model_number):
            flash("Provide the equipment brand and model for this service request.", "error")
            return None
        if service_type == "warranty-support" and not serial_number:
            flash("Provide the equipment serial number for a warranty support request.", "error")
            return None
        if purchase_date:
            try:
                parsed_purchase_date = datetime.strptime(purchase_date, "%Y-%m-%d").date()
            except ValueError:
                flash("Enter a valid purchase date.", "error")
                return None
            if parsed_purchase_date > datetime.now().date():
                flash("Purchase date cannot be in the future.", "error")
                return None
        if not equipment:
            equipment = SERVICE_PAGES[service_type]["label"]
        if service_type != "technical-support":
            issue_type = SERVICE_PAGES[service_type]["label"]
            priority = "Normal"

    try:
        attachment = read_service_attachment()
    except ValueError as error:
        flash(str(error), "error")
        return None
    if attachment and service_type != "repair":
        flash("File attachments are accepted on equipment repair requests only.", "error")
        return None

    ticket_id = generate_service_ticket_id()
    attachment_key = None
    attachment_name = None
    saved_file = None
    if attachment:
        attachment_name, extension, content = attachment
        attachment_key = f"{secrets.token_hex(16)}{extension}"
        try:
            SERVICE_UPLOAD_FOLDER.mkdir(parents=True, exist_ok=True)
            saved_file = SERVICE_UPLOAD_FOLDER / attachment_key
            saved_file.write_bytes(content)
        except OSError:
            logger.exception("Could not save an attachment for service ticket %s.", ticket_id)
            flash("The attachment could not be stored. Please try again without it or contact support.", "error")
            return None

    db = get_db()
    try:
        cursor = db.execute(
            """INSERT INTO service_requests
               (name,email,phone,equipment,issue,location,status,ticket_id,service_type,clinic_name,
                equipment_category,brand,model_number,serial_number,purchase_date,preferred_method,
                issue_type,priority,description,attachment_key,attachment_name)
               VALUES (?,?,?,?,?,?,'New',?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                name, email, phone, equipment or SERVICE_PAGES[service_type]["label"], description,
                location, ticket_id, service_type, clinic_name, equipment_category, brand, model_number,
                serial_number, purchase_date or None, preferred_method, issue_type, priority, description,
                attachment_key, attachment_name,
            ),
        )
        db.execute(
            """INSERT INTO service_request_history
               (service_request_id,event_type,details,to_status)
               VALUES (?,'Submitted','Service request received.', 'New')""",
            (cursor.lastrowid,),
        )
        customer = get_db().execute(
            """SELECT c.id FROM customers c JOIN users u ON u.id=c.user_id
               WHERE c.id=? AND u.is_active=1""",
            (session.get("customer_id"),),
        ).fetchone() if session.get("customer_id") else None
        if customer:
            db.execute(
                "UPDATE service_requests SET customer_id=? WHERE id=?",
                (customer["id"],cursor.lastrowid),
            )
        if attachment_key:
            content_types = {
                ".jpg": "image/jpeg",
                ".jpeg": "image/jpeg",
                ".png": "image/png",
                ".webp": "image/webp",
                ".pdf": "application/pdf",
            }
            db.execute(
                """INSERT INTO ticket_attachments
                   (service_request_id,storage_key,original_name,content_type,file_size)
                   VALUES (?,?,?,?,?)""",
                (
                    cursor.lastrowid, attachment_key, attachment_name,
                    content_types[Path(attachment_key).suffix.casefold()], len(content),
                ),
            )
        db.commit()
    except sqlite3.Error:
        db.rollback()
        if saved_file and saved_file.exists():
            try:
                saved_file.unlink()
            except OSError:
                logger.exception("Could not remove orphaned attachment for ticket %s.", ticket_id)
        raise
    return ticket_id


@app.get("/services")
def services():
    service_pages = service_pages_with_catalog_images()
    return render_template(
        "services.html",
        service_pages=service_pages,
        page_description=(
            f"Explore installation, maintenance, RVG repair, technical support, training, "
            f"and warranty enquiry paths from {TM_CORP['name']}."
        ),
    )


@app.route("/services/<service_type>", methods=["GET", "POST"])
def service_page(service_type):
    service = service_pages_with_catalog_images().get(service_type)
    if service is None:
        abort(404)
    if request.method == "POST":
        ticket_id = save_service_ticket(service_type)
        if ticket_id:
            return redirect(url_for("service_ticket_confirmation", ticket_id=ticket_id))
        return redirect(url_for("service_page", service_type=service_type))
    return render_template(
        "service_page.html",
        service=service,
        service_type=service_type,
        categories=SERVICE_CATEGORIES,
        methods=SERVICE_METHODS,
        issue_types=SUPPORT_ISSUE_TYPES,
        priorities=SUPPORT_PRIORITIES,
        purchase_date_max=datetime.now().date().isoformat(),
        page_description=(
            f"{service['description']} Submit a service request for review; "
            "coverage and availability must be confirmed."
        )[:160],
    )


@app.get("/service-tickets/<ticket_id>")
def service_ticket_confirmation(ticket_id):
    ticket = get_db().execute(
        "SELECT ticket_id,service_type,status FROM service_requests WHERE ticket_id=?",
        (ticket_id,),
    ).fetchone()
    if ticket is None:
        abort(404)
    service = SERVICE_PAGES.get(ticket["service_type"])
    return render_template(
        "service_confirmation.html",
        ticket=ticket,
        service=service,
        robots_meta="noindex,nofollow",
    )


@app.route("/support", methods=["GET", "POST"])
def support():
    if request.method == "POST":
        ticket_id = save_service_ticket("technical-support", legacy_compat=True)
        if ticket_id:
            return redirect(url_for("service_ticket_confirmation", ticket_id=ticket_id))
        return redirect(url_for("services"))
    return redirect(url_for("services"))


def checkout_auth_redirect():
    customer_id = session.get("customer_id")
    customer = get_db().execute(
        """SELECT c.id,u.id AS user_id FROM customers c
           JOIN users u ON u.id=c.user_id
           WHERE c.id=? AND u.role='customer' AND u.is_active=1""",
        (customer_id,),
    ).fetchone() if customer_id else None
    if customer is None:
        session.pop("customer_id", None)
        session.pop("user_id", None)
        return redirect(url_for("account", next="checkout"))
    session["user_id"] = customer["user_id"]
    return None


def checkout_details(customer):
    phone = clean(request.form.get("phone"), 40)
    if not 7 <= len(re.sub(r"\D", "", phone)) <= 15:
        raise ValueError("Enter a valid phone number with 7 to 15 digits.")
    shipping = {
        "name": clean(request.form.get("shipping_name"), 160) or customer["name"],
        "phone": phone,
        "address": clean(request.form.get("shipping_address"), 500),
        "city": clean(request.form.get("shipping_city"), 120),
        "state": clean(request.form.get("shipping_state"), 120),
        "postal_code": clean(request.form.get("shipping_postal_code"), 20),
        "country": clean(request.form.get("shipping_country"), 80) or "India",
    }
    if request.form.get("billing_same") == "1":
        billing = dict(shipping)
    else:
        billing = {
            "name": clean(request.form.get("billing_name"), 160) or customer["name"],
            "phone": phone,
            "address": clean(request.form.get("billing_address"), 500),
            "city": clean(request.form.get("billing_city"), 120),
            "state": clean(request.form.get("billing_state"), 120),
            "postal_code": clean(request.form.get("billing_postal_code"), 20),
            "country": clean(request.form.get("billing_country"), 80) or "India",
        }
    for address in (shipping, billing):
        if (
            not address["name"]
            or not address["phone"]
            or not address["address"]
            or not address["city"]
            or not address["state"]
            or not address["postal_code"]
            or not address["country"]
        ):
            raise ValueError("Complete all required billing and shipping address fields.")
    return phone, shipping, billing


@app.get("/checkout")
def checkout():
    auth_redirect = checkout_auth_redirect()
    if auth_redirect:
        return auth_redirect
    products, subtotal = get_cart_products()
    if not products or any(product.get("unavailable") for product in products):
        flash("Add available direct-purchase products to your cart before checkout.", "error")
        return redirect(url_for("cart"))
    customer = get_db().execute(
        "SELECT id,name,email FROM customers WHERE id = ?", (session["customer_id"],)
    ).fetchone()
    if customer is None:
        session.pop("customer_id", None)
        return redirect(url_for("account", next="checkout"))
    pricing_error = None
    try:
        totals = calculate_order_totals(subtotal, get_cart_coupon_code())
    except (ValueError, StoreConfigurationError) as error:
        logger.error("Checkout pricing failed: %s", error)
        totals = None
        pricing_error = str(error) if isinstance(error, ValueError) else (
            "Checkout pricing is temporarily unavailable. Please try again later."
        )
    try:
        payments_available = razorpay_credentials() is not None and store_is_live()
    except StoreConfigurationError:
        logger.error("Razorpay credentials are incomplete.")
        payments_available = False
    return render_template(
        "checkout.html",
        products=products,
        totals=totals,
        customer=customer,
        payments_available=payments_available,
        pricing_error=pricing_error,
    )


@app.post("/checkout/create-payment")
def create_checkout_payment():
    auth_redirect = checkout_auth_redirect()
    if auth_redirect:
        return auth_redirect
    products, subtotal = get_cart_products()
    if not products or any(product.get("unavailable") for product in products):
        flash("Your cart contains unavailable products. Review it before checkout.", "error")
        return redirect(url_for("cart"))
    customer = get_db().execute(
        "SELECT id,name,email FROM customers WHERE id = ?", (session["customer_id"],)
    ).fetchone()
    if customer is None:
        session.pop("customer_id", None)
        return redirect(url_for("account", next="checkout"))
    try:
        phone, shipping, billing = checkout_details(customer)
        totals = calculate_order_totals(subtotal, get_cart_coupon_code())
        credentials = razorpay_credentials()
        if credentials is None or not store_is_live():
            raise StoreConfigurationError(
                "Online payments are not enabled. Configure Razorpay and explicitly set STORE_LIVE=1 after verifying the catalog."
            )
        if totals["total"] <= 0:
            raise ValueError("The order total must be greater than zero.")
        order_number = generate_order_number()
        gateway_order_id = create_razorpay_order(order_number, totals["total"])
    except ValueError as error:
        flash(str(error), "error")
        return redirect(url_for("checkout"))
    except StoreConfigurationError as error:
        flash(str(error), "error")
        return redirect(url_for("checkout"))
    except PaymentGatewayError:
        logger.warning("Razorpay order creation failed for customer ID %s.", customer["id"])
        flash("The payment provider is unavailable. No order has been placed or charged.", "error")
        return redirect(url_for("checkout"))

    address_summary = ", ".join(
        (shipping["address"], shipping["city"], shipping["state"], shipping["postal_code"], shipping["country"])
    )
    product_summary = products[0]["name"] if len(products) == 1 else f"{len(products)} products"
    total_quantity = sum(product["quantity"] for product in products)
    db = get_db()
    cursor = db.execute(
        """INSERT INTO orders
           (name,email,phone,address,product,quantity,unit_price,status,order_number,customer_id,
            subtotal,shipping_amount,tax_amount,discount_amount,coupon_code,currency,payment_status,
            payment_provider,gateway_order_id,billing_name,billing_email,billing_phone,billing_address,
            billing_city,billing_state,billing_postal_code,billing_country,shipping_name,shipping_phone,
            shipping_address,shipping_city,shipping_state,shipping_postal_code,shipping_country)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            shipping["name"], customer["email"], phone, address_summary, product_summary, total_quantity,
            subtotal, "Awaiting payment", order_number, customer["id"], totals["subtotal"],
            totals["shipping"], totals["tax"], totals["discount"],
            totals["coupon"]["code"] if totals["coupon"] else None, "INR", "created", "razorpay",
            gateway_order_id, billing["name"], customer["email"], phone, billing["address"],
            billing["city"], billing["state"], billing["postal_code"], billing["country"],
            shipping["name"], phone, shipping["address"], shipping["city"], shipping["state"],
            shipping["postal_code"], shipping["country"],
        ),
    )
    order_id = cursor.lastrowid
    db.executemany(
        """INSERT INTO order_items
           (order_id,product_id,product_name,model_number,sku,quantity,unit_price,line_total)
           VALUES (?,?,?,?,?,?,?,?)""",
        [
            (
                order_id, product["id"], product["name"], product.get("model_number") or "",
                product.get("sku") or "", product["quantity"], product["price"], product["line_total"],
            )
            for product in products
        ],
    )
    db.execute(
        """INSERT INTO payments
           (order_id,provider,provider_order_id,amount,currency,status)
           VALUES (?, 'razorpay', ?, ?, 'INR', 'created')""",
        (order_id, gateway_order_id, totals["total"]),
    )
    db.commit()
    session["pending_order_number"] = order_number
    return render_template(
        "checkout_payment.html",
        order_number=order_number,
        gateway_order_id=gateway_order_id,
        public_key=credentials[0],
        customer=customer,
        phone=phone,
        total=totals["total"],
    )


def mark_order_captured(order, payment_id):
    db = get_db()
    db.execute("BEGIN IMMEDIATE")
    current = db.execute("SELECT * FROM orders WHERE id = ?", (order["id"],)).fetchone()
    if current is None:
        db.rollback()
        raise ValueError("The order no longer exists.")
    if current["payment_status"] == "captured":
        if current["gateway_payment_id"] != payment_id:
            db.rollback()
            raise ValueError("A different payment has already been recorded for this order.")
        db.commit()
        return current
    db.execute(
        """UPDATE orders SET payment_status='captured',gateway_payment_id=?,
           status='Confirmed' WHERE id=?""",
        (payment_id, order["id"]),
    )
    payment_update = db.execute(
        """UPDATE payments SET provider_payment_id=?,status='captured',
           signature_verified=1,updated_at=CURRENT_TIMESTAMP
           WHERE order_id=? AND provider_order_id=?""",
        (payment_id, order["id"], order["gateway_order_id"]),
    )
    if payment_update.rowcount == 0:
        db.execute(
            """INSERT INTO payments
               (order_id,provider,provider_order_id,provider_payment_id,amount,currency,status,
                signature_verified)
               VALUES (?,?,?,?,?,?, 'captured',1)""",
            (
                order["id"], order["payment_provider"] or "razorpay",
                order["gateway_order_id"], payment_id, order["total_amount"], order["currency"],
            ),
        )
    if current["coupon_code"]:
        db.execute(
            "UPDATE coupons SET uses_count=uses_count+1 WHERE code = ? COLLATE NOCASE",
            (current["coupon_code"],),
        )
    db.commit()
    return db.execute("SELECT * FROM orders WHERE id = ?", (order["id"],)).fetchone()


@app.post("/checkout/verify")
def verify_checkout_payment():
    auth_redirect = checkout_auth_redirect()
    if auth_redirect:
        return auth_redirect
    order_number = clean(request.form.get("order_number"), 40)
    supplied_order_id = clean(request.form.get("razorpay_order_id"), 80)
    payment_id = clean(request.form.get("razorpay_payment_id"), 80)
    signature = clean(request.form.get("razorpay_signature"), 128)
    order = get_db().execute(
        "SELECT * FROM orders WHERE order_number=? AND customer_id=?",
        (order_number, session["customer_id"]),
    ).fetchone()
    if order is None or order["gateway_order_id"] != supplied_order_id:
        abort(404)
    try:
        _, secret = razorpay_credentials() or (None, None)
    except StoreConfigurationError:
        logger.error("Razorpay credentials are incomplete during payment verification.")
        flash("Payment verification is unavailable. Contact support with your order number.", "error")
        return redirect(url_for("account"))
    if not secret:
        flash("Payment verification is unavailable. Contact support with your order number.", "error")
        return redirect(url_for("account"))
    signed_payload = f"{supplied_order_id}|{payment_id}".encode("utf-8")
    expected_signature = hmac.new(secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()
    if (
        not re.fullmatch(r"pay_[A-Za-z0-9]{6,80}", payment_id)
        or not re.fullmatch(r"[0-9a-f]{64}", signature)
        or not hmac.compare_digest(expected_signature, signature)
    ):
        logger.warning("Rejected invalid Razorpay signature for order %s.", order_number)
        flash("Payment could not be verified. No paid status was recorded.", "error")
        return redirect(url_for("account"))
    try:
        payment = razorpay_request("GET", f"/payments/{payment_id}")
    except (PaymentGatewayError, StoreConfigurationError):
        flash("The payment provider could not verify the transaction yet. Your order remains pending.", "error")
        return redirect(url_for("account"))
    if (
        payment.get("order_id") != order["gateway_order_id"]
        or payment.get("amount") != order["total_amount"] * 100
        or payment.get("currency") != order["currency"]
    ):
        logger.error("Razorpay payment details did not match order %s.", order_number)
        flash("Payment details did not match this order. Please contact support.", "error")
        return redirect(url_for("account"))
    if payment.get("status") != "captured":
        payment_status = payment.get("status")
        if payment_status in {"authorized", "failed"}:
            get_db().execute(
                "UPDATE orders SET payment_status=? WHERE id=? AND payment_status!='captured'",
                (payment_status, order["id"]),
            )
            get_db().execute(
                """UPDATE payments SET status=?,updated_at=CURRENT_TIMESTAMP
                   WHERE order_id=? AND provider_order_id=? AND status!='captured'""",
                (payment_status, order["id"], order["gateway_order_id"]),
            )
            get_db().commit()
        flash("The payment has not been captured. Your order is not yet confirmed.", "error")
        return redirect(url_for("account"))
    try:
        mark_order_captured(order, payment_id)
    except ValueError as error:
        logger.error("Payment state conflict for order %s: %s", order_number, error)
        flash("Payment needs manual verification. Please contact support with your order number.", "error")
        return redirect(url_for("account"))
    clear_cart()
    session.pop("pending_order_number", None)
    return redirect(url_for("order_confirmation", order_number=order_number))


@app.post("/payments/razorpay/webhook")
def razorpay_webhook():
    webhook_secret = os.environ.get("RAZORPAY_WEBHOOK_SECRET", "").strip()
    if not webhook_secret:
        abort(503, description="Payment webhook is not configured.")
    supplied_signature = request.headers.get("X-Razorpay-Signature", "")
    expected_signature = hmac.new(
        webhook_secret.encode("utf-8"), request.get_data(cache=True), hashlib.sha256
    ).hexdigest()
    if (
        not re.fullmatch(r"[0-9a-f]{64}", supplied_signature)
        or not hmac.compare_digest(expected_signature, supplied_signature)
    ):
        abort(400, description="Invalid payment webhook signature.")
    try:
        event = json.loads(request.get_data(as_text=True))
    except json.JSONDecodeError:
        abort(400, description="Invalid payment webhook payload.")
    if not isinstance(event, dict):
        abort(400, description="Invalid payment webhook payload.")
    if event.get("event") != "payment.captured":
        return {"received": True}, 200
    payload = event.get("payload")
    payment_payload = payload.get("payment") if isinstance(payload, dict) else None
    payment = payment_payload.get("entity") if isinstance(payment_payload, dict) else None
    if not isinstance(payment, dict) or payment.get("status") != "captured":
        abort(400, description="Invalid captured payment payload.")
    order = get_db().execute(
        "SELECT * FROM orders WHERE gateway_order_id=? AND payment_provider='razorpay'",
        (payment.get("order_id"),),
    ).fetchone()
    if order is None:
        abort(404, description="Payment order not found.")
    if (
        payment.get("amount") != order["total_amount"] * 100
        or payment.get("currency") != order["currency"]
        or not payment.get("id")
    ):
        logger.error("Razorpay webhook amount or currency mismatch for order %s.", order["order_number"])
        abort(400, description="Payment does not match the order.")
    try:
        mark_order_captured(order, payment["id"])
    except ValueError:
        abort(409, description="Payment conflicts with the current order state.")
    return {"received": True}, 200


@app.get("/orders/<order_number>")
def order_confirmation(order_number):
    auth_redirect = checkout_auth_redirect()
    if auth_redirect:
        return auth_redirect
    order = get_db().execute(
        "SELECT * FROM orders WHERE order_number=? AND customer_id=?",
        (order_number, session["customer_id"]),
    ).fetchone()
    if order is None:
        abort(404)
    items = get_db().execute(
        "SELECT * FROM order_items WHERE order_id=? ORDER BY id", (order["id"],)
    ).fetchall()
    return render_template("order_success.html", order=order, items=items)


@app.post("/orders/<order_number>/pay")
def continue_order_payment(order_number):
    auth_redirect = checkout_auth_redirect()
    if auth_redirect:
        return auth_redirect
    order = get_db().execute(
        "SELECT * FROM orders WHERE order_number=? AND customer_id=?",
        (order_number, session["customer_id"]),
    ).fetchone()
    if order is None:
        abort(404)
    if order["payment_status"] == "captured":
        return redirect(url_for("order_confirmation", order_number=order_number))
    if order["payment_provider"] != "razorpay" or not order["gateway_order_id"]:
        abort(400, description="This order does not have a retryable payment.")
    try:
        credentials = razorpay_credentials()
    except StoreConfigurationError:
        credentials = None
    if credentials is None or not store_is_live():
        flash("Online payment is not available. Your order remains unconfirmed.", "error")
        return redirect(url_for("order_confirmation", order_number=order_number))
    customer = get_db().execute(
        "SELECT id,name,email FROM customers WHERE id=?", (session["customer_id"],)
    ).fetchone()
    if customer is None:
        session.pop("customer_id", None)
        return redirect(url_for("account"))
    return render_template(
        "checkout_payment.html",
        order_number=order_number,
        gateway_order_id=order["gateway_order_id"],
        public_key=credentials[0],
        customer=customer,
        phone=order["shipping_phone"],
        total=order["total_amount"],
    )


@app.route("/purchase/<slug>", methods=["GET", "POST"])
def purchase(slug):
    product = get_product_by_slug(slug)
    if product is None:
        abort(404)
    if not product["purchase"] or product["price"] is None:
        return redirect(url_for("request_quote", product=product["name"]))
    if product["availability"] in {"out_of_stock", "quote_only"}:
        flash("This product is not currently available for direct purchase.", "error")
        return redirect(url_for("product_detail", slug=slug))
    cart_items = get_cart_items()
    if cart_items.get(slug, 0) < 100:
        cart_items[slug] = cart_items.get(slug, 0) + 1
        persist_cart_items(cart_items)
    flash("Review your cart and complete checkout to place an order.", "success")
    return redirect(url_for("cart"))


def admin_required():
    admin_id = session.get("admin_user_id")
    if not admin_id:
        return redirect(url_for("admin_login"))
    admin = get_db().execute(
        "SELECT id,is_active FROM admin_users WHERE id=?", (admin_id,)
    ).fetchone()
    if admin is None or not admin["is_active"]:
        session.clear()
        return redirect(url_for("admin_login"))
    return None


@app.route("/admin", methods=["GET", "POST"])
def admin_login():
    if session.get("admin_user_id"):
        return redirect(url_for("admin_dashboard"))
    if request.method == "POST":
        username = clean(
            request.form.get("username") or os.environ.get("ADMIN_USERNAME", "admin"), 80
        )
        supplied_password = request.form.get("password", "")
        admin = get_db().execute(
            """SELECT id,password_hash,is_active FROM admin_users
               WHERE username=? COLLATE NOCASE""",
            (username,),
        ).fetchone()
        if admin and admin["is_active"] and check_password_hash(admin["password_hash"], supplied_password):
            get_db().execute(
                "UPDATE admin_users SET last_login_at=CURRENT_TIMESTAMP WHERE id=?",
                (admin["id"],),
            )
            get_db().commit()
            session.clear()
            session["admin_authenticated"] = True
            session["admin_user_id"] = admin["id"]
            session["csrf_token"] = secrets.token_urlsafe(32)
            return redirect(url_for("admin_dashboard"))
        flash("The username or password was not accepted.", "error")
    return render_template("admin_login.html")


@app.route("/admin/dashboard", methods=["GET", "POST"])
def admin_dashboard():
    auth_redirect = admin_required()
    if auth_redirect:
        return auth_redirect
    if request.method == "POST":
        entity = request.form.get("entity")
        try:
            record_id = int(request.form.get("record_id", ""))
        except ValueError:
            abort(400)
        status = clean(request.form.get("status"), 40)
        if entity == "quote":
            if status not in QUOTE_STATUSES:
                abort(400)
            db = get_db()
            quote = db.execute("SELECT status FROM quotes WHERE id = ?", (record_id,)).fetchone()
            if quote is None:
                abort(404)
            if quote["status"] != status:
                db.execute("UPDATE quotes SET status = ? WHERE id = ?", (status, record_id))
                db.execute(
                    """INSERT INTO quote_history
                       (quote_id,event_type,details,from_status,to_status)
                       VALUES (?,'Status updated','Status changed by admin.',?,?)""",
                    (record_id, quote["status"], status),
                )
                db.commit()
            return redirect(url_for("admin_quote_detail", quote_id=record_id))
        tables = {"quote": "quotes", "service": "service_requests", "order": "orders"}
        allowed_statuses = {"service": set(SERVICE_STATUSES), "order": set(ORDER_STATUSES)}
        if entity not in tables or status not in allowed_statuses[entity]:
            abort(400)
        db = get_db()
        if entity == "service":
            ticket = db.execute(
                "SELECT status FROM service_requests WHERE id=?", (record_id,)
            ).fetchone()
            if ticket is None:
                abort(404)
            if ticket["status"] != status:
                db.execute("UPDATE service_requests SET status=? WHERE id=?", (status, record_id))
                db.execute(
                    """INSERT INTO service_request_history
                       (service_request_id,event_type,details,from_status,to_status)
                       VALUES (?,'Status updated','Status changed by admin.',?,?)""",
                    (record_id, ticket["status"], status),
                )
                db.commit()
            return redirect(url_for("admin_service_ticket", ticket_id=record_id))
        if entity == "order" and status == "Confirmed":
            order = db.execute(
                "SELECT payment_status FROM orders WHERE id = ?", (record_id,)
            ).fetchone()
            if order is None:
                abort(404)
            if order["payment_status"] not in {"captured", "not_applicable"}:
                abort(400, description="An order cannot be confirmed before payment is captured.")
        db.execute(f"UPDATE {tables[entity]} SET status = ? WHERE id = ?", (status, record_id))
        db.commit()
        flash("Record status updated.", "success")
        return redirect(url_for("admin_dashboard"))
    db = get_db()
    service_requests = db.execute("SELECT * FROM service_requests ORDER BY id DESC LIMIT 100").fetchall()
    orders = db.execute("SELECT * FROM orders ORDER BY id DESC LIMIT 100").fetchall()
    counts = {
        "quotes": db.execute("SELECT COUNT(*) FROM quotes").fetchone()[0],
        "service_requests": db.execute("SELECT COUNT(*) FROM service_requests").fetchone()[0],
        "orders": db.execute("SELECT COUNT(*) FROM orders").fetchone()[0],
        "products": db.execute("SELECT COUNT(*) FROM products WHERE is_published = 1").fetchone()[0],
    }
    return render_template(
        "admin.html",
        service_requests=service_requests,
        orders=orders,
        counts=counts,
        service_statuses=SERVICE_STATUSES,
    )


@app.get("/admin/service-tickets")
def admin_service_tickets():
    auth_redirect = admin_required()
    if auth_redirect:
        return auth_redirect
    search = clean(request.args.get("q"), 120)
    status = clean(request.args.get("status"), 40)
    service_type = clean(request.args.get("service_type"), 40)
    if status and status not in SERVICE_STATUSES:
        abort(400, description="Unknown service ticket status.")
    if service_type and service_type not in SERVICE_TYPES:
        abort(400, description="Unknown service type.")
    conditions = []
    params = []
    if status:
        conditions.append("status=?")
        params.append(status)
    if service_type:
        conditions.append("service_type=?")
        params.append(service_type)
    if search:
        pattern = f"%{search}%"
        conditions.append(
            """(ticket_id LIKE ? OR name LIKE ? OR email LIKE ? OR phone LIKE ?
               OR clinic_name LIKE ? OR brand LIKE ? OR model_number LIKE ? OR serial_number LIKE ?
               OR equipment LIKE ? OR description LIKE ?)"""
        )
        params.extend([pattern] * 10)
    where = " WHERE " + " AND ".join(conditions) if conditions else ""
    tickets = get_db().execute(
        f"SELECT * FROM service_requests{where} ORDER BY id DESC LIMIT 200", params
    ).fetchall()
    return render_template(
        "admin_service_tickets.html",
        tickets=tickets,
        search=search,
        selected_status=status,
        selected_type=service_type,
        service_statuses=SERVICE_STATUSES,
        service_pages=SERVICE_PAGES,
    )


@app.route("/admin/service-tickets/<int:ticket_id>", methods=["GET", "POST"])
def admin_service_ticket(ticket_id):
    auth_redirect = admin_required()
    if auth_redirect:
        return auth_redirect
    db = get_db()
    ticket = db.execute("SELECT * FROM service_requests WHERE id=?", (ticket_id,)).fetchone()
    if ticket is None:
        abort(404)
    if request.method == "POST":
        action = request.form.get("action")
        if action == "status":
            status = clean(request.form.get("status"), 40)
            if status not in SERVICE_STATUSES:
                abort(400, description="Unknown service ticket status.")
            if ticket["status"] != status:
                db.execute("UPDATE service_requests SET status=? WHERE id=?", (status, ticket_id))
                db.execute(
                    """INSERT INTO service_request_history
                       (service_request_id,event_type,details,from_status,to_status)
                       VALUES (?,'Status updated','Status changed by admin.',?,?)""",
                    (ticket_id, ticket["status"], status),
                )
                db.commit()
                flash("Service ticket status updated.", "success")
        elif action == "note":
            note = clean(request.form.get("note"), 2000)
            if not note:
                flash("Enter an internal note before saving.", "error")
            else:
                db.execute(
                    "INSERT INTO service_request_notes (service_request_id,note) VALUES (?,?)",
                    (ticket_id, note),
                )
                db.execute(
                    """INSERT INTO service_request_history
                       (service_request_id,event_type,details)
                       VALUES (?,'Internal note added','Private admin note added.')""",
                    (ticket_id,),
                )
                db.commit()
                flash("Internal note saved.", "success")
        else:
            abort(400, description="Choose a valid ticket action.")
        return redirect(url_for("admin_service_ticket", ticket_id=ticket_id))
    notes = db.execute(
        """SELECT note,author,created_at FROM service_request_notes
           WHERE service_request_id=? ORDER BY id DESC""",
        (ticket_id,),
    ).fetchall()
    history = db.execute(
        """SELECT event_type,details,from_status,to_status,created_at
           FROM service_request_history WHERE service_request_id=? ORDER BY id DESC""",
        (ticket_id,),
    ).fetchall()
    return render_template(
        "admin_service_ticket.html",
        ticket=ticket,
        notes=notes,
        history=history,
        service=SERVICE_PAGES.get(ticket["service_type"]),
        service_statuses=SERVICE_STATUSES,
    )


@app.get("/admin/service-tickets/<int:ticket_id>/attachment")
def admin_service_attachment(ticket_id):
    auth_redirect = admin_required()
    if auth_redirect:
        return auth_redirect
    ticket = get_db().execute(
        """SELECT storage_key AS attachment_key,original_name AS attachment_name
           FROM ticket_attachments WHERE service_request_id=? ORDER BY id DESC LIMIT 1""",
        (ticket_id,),
    ).fetchone()
    if ticket is None or not ticket["attachment_key"]:
        abort(404)
    attachment_key = ticket["attachment_key"]
    if not re.fullmatch(r"[a-f0-9]{32}\.(?:jpg|jpeg|png|webp|pdf)", attachment_key):
        logger.error("Unexpected attachment key for service request %s.", ticket_id)
        abort(404)
    response = send_from_directory(
        SERVICE_UPLOAD_FOLDER,
        attachment_key,
        as_attachment=True,
        download_name=secure_filename(ticket["attachment_name"] or attachment_key),
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.route("/admin/orders/<int:order_id>", methods=["GET", "POST"])
def admin_order_detail(order_id):
    auth_redirect = admin_required()
    if auth_redirect:
        return auth_redirect
    db = get_db()
    order = db.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
    if order is None:
        abort(404)
    if request.method == "POST":
        status = clean(request.form.get("status"), 40)
        if status not in ORDER_STATUSES:
            abort(400)
        if status == "Confirmed" and order["payment_status"] not in {"captured", "not_applicable"}:
            abort(400, description="An order cannot be confirmed before payment is captured.")
        db.execute("UPDATE orders SET status=? WHERE id=?", (status, order_id))
        db.commit()
        flash("Order status updated.", "success")
        return redirect(url_for("admin_order_detail", order_id=order_id))
    items = db.execute(
        "SELECT * FROM order_items WHERE order_id=? ORDER BY id", (order_id,)
    ).fetchall()
    return render_template(
        "admin_order_detail.html",
        order=order,
        items=items,
        order_statuses=ORDER_STATUSES,
    )


def admin_quote_search_clause():
    search = clean(request.args.get("q"), 120)
    status = clean(request.args.get("status"), 40)
    if status and status not in QUOTE_STATUSES:
        abort(400, description="Unknown quote enquiry status.")
    conditions = []
    params = []
    if status:
        conditions.append("q.status = ?")
        params.append(status)
    if search:
        pattern = f"%{search}%"
        conditions.append(
            """(q.enquiry_id LIKE ? OR q.name LIKE ? OR q.email LIKE ? OR q.phone LIKE ?
               OR q.organisation LIKE ? OR q.city LIKE ? OR q.state LIKE ? OR q.product LIKE ?
               OR q.message LIKE ? OR EXISTS (
                   SELECT 1 FROM quote_items qi
                   WHERE qi.quote_id = q.id AND (qi.product_name LIKE ? OR qi.model_number LIKE ?)
               ))"""
        )
        params.extend([pattern] * 11)
    return search, status, " WHERE " + " AND ".join(conditions) if conditions else "", params


@app.get("/admin/quotes")
def admin_quotes():
    auth_redirect = admin_required()
    if auth_redirect:
        return auth_redirect
    search, status, where_sql, params = admin_quote_search_clause()
    db = get_db()
    total = db.execute("SELECT COUNT(*) FROM quotes q" + where_sql, params).fetchone()[0]
    per_page = 30
    pages = max(1, (total + per_page - 1) // per_page)
    try:
        page = int(request.args.get("page", "1"))
    except ValueError:
        abort(400, description="Page must be a whole number.")
    if page < 1:
        abort(400, description="Page must be greater than zero.")
    if page > pages:
        return redirect(url_for("admin_quotes", q=search, status=status, page=pages))
    quotes = db.execute(
        """SELECT q.*,
                  COALESCE((SELECT group_concat(
                                qi.product_name ||
                                CASE WHEN qi.model_number != '' THEN ' (' || qi.model_number || ')' ELSE '' END,
                                ', ')
                            FROM quote_items qi WHERE qi.quote_id = q.id), q.product) AS item_summary
           FROM quotes q""" + where_sql + """
           ORDER BY q.id DESC LIMIT ? OFFSET ?""",
        tuple(params) + (per_page, (page - 1) * per_page),
    ).fetchall()
    return render_template(
        "admin_quotes.html",
        quotes=quotes,
        statuses=QUOTE_STATUSES,
        selected_status=status,
        search=search,
        page=page,
        pages=pages,
        total=total,
    )


@app.route("/admin/quotes/<int:quote_id>", methods=["GET", "POST"])
def admin_quote_detail(quote_id):
    auth_redirect = admin_required()
    if auth_redirect:
        return auth_redirect
    db = get_db()
    quote = db.execute("SELECT * FROM quotes WHERE id = ?", (quote_id,)).fetchone()
    if quote is None:
        abort(404)
    if request.method == "POST":
        action = request.form.get("action")
        if action == "status":
            status = clean(request.form.get("status"), 40)
            if status not in QUOTE_STATUSES:
                abort(400, description="Unknown quote enquiry status.")
            if status != quote["status"]:
                db.execute("UPDATE quotes SET status = ? WHERE id = ?", (status, quote_id))
                db.execute(
                    """INSERT INTO quote_history
                       (quote_id,event_type,details,from_status,to_status)
                       VALUES (?,'Status updated','Status changed by admin.',?,?)""",
                    (quote_id, quote["status"], status),
                )
                db.commit()
            flash("Enquiry status updated.", "success")
        elif action == "note":
            note = clean(request.form.get("note"), 4000)
            if not note:
                flash("Enter a note before saving.", "error")
            else:
                db.execute("INSERT INTO quote_notes (quote_id,note) VALUES (?,?)", (quote_id, note))
                db.execute(
                    "INSERT INTO quote_history (quote_id,event_type,details) VALUES (?,'Internal note added','An internal note was added.')",
                    (quote_id,),
                )
                db.commit()
                flash("Internal note saved.", "success")
        else:
            abort(400, description="Unknown enquiry action.")
        return redirect(url_for("admin_quote_detail", quote_id=quote_id))

    items = db.execute(
        "SELECT product_name,model_number,quantity FROM quote_items WHERE quote_id = ? ORDER BY position,id",
        (quote_id,),
    ).fetchall()
    if not items and quote["product"] and quote["product"] != "General enquiry":
        items = [{"product_name": quote["product"], "model_number": "", "quantity": quote["quantity"]}]
    notes = db.execute(
        "SELECT note,author,created_at FROM quote_notes WHERE quote_id = ? ORDER BY id DESC",
        (quote_id,),
    ).fetchall()
    history = db.execute(
        """SELECT event_type,details,from_status,to_status,created_at
           FROM quote_history WHERE quote_id = ? ORDER BY id DESC""",
        (quote_id,),
    ).fetchall()
    return render_template(
        "admin_quote_detail.html",
        quote=quote,
        items=items,
        notes=notes,
        history=history,
        statuses=QUOTE_STATUSES,
    )


def csv_safe(value):
    value = "" if value is None else str(value)
    if value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


@app.get("/admin/quotes/export.csv")
def admin_quote_export():
    auth_redirect = admin_required()
    if auth_redirect:
        return auth_redirect
    search, status, where_sql, params = admin_quote_search_clause()
    rows = get_db().execute(
        "SELECT q.* FROM quotes q" + where_sql + " ORDER BY q.id DESC",
        params,
    ).fetchall()
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(
        [
            "Enquiry ID", "Received", "Status", "Full Name", "Company / Clinic", "Email",
            "Phone", "City", "State", "Preferred Contact", "Products", "Models",
            "Quantities", "Message",
        ]
    )
    db = get_db()
    for quote in rows:
        items = db.execute(
            "SELECT product_name,model_number,quantity FROM quote_items WHERE quote_id = ? ORDER BY position,id",
            (quote["id"],),
        ).fetchall()
        product_names = "; ".join(item["product_name"] for item in items) or quote["product"]
        models = "; ".join(item["model_number"] for item in items if item["model_number"])
        quantities = "; ".join(str(item["quantity"]) for item in items) or str(quote["quantity"])
        writer.writerow(
            csv_safe(value)
            for value in (
                quote["enquiry_id"], quote["created_at"], quote["status"], quote["name"],
                quote["organisation"], quote["email"], quote["phone"], quote["city"],
                quote["state"], quote["preferred_contact"], product_names, models,
                quantities, quote["message"],
            )
        )
    response = make_response(output.getvalue())
    response.headers["Content-Type"] = "text/csv; charset=utf-8"
    response.headers["Content-Disposition"] = 'attachment; filename="quote-enquiries.csv"'
    return response


@app.route("/admin/products", methods=["GET", "POST"])
def admin_products():
    auth_redirect = admin_required()
    if auth_redirect:
        return auth_redirect
    db = get_db()
    if request.method == "POST":
        try:
            product_id = int(request.form.get("product_id", ""))
        except ValueError:
            abort(400, description="A valid product ID is required.")
        purchase_mode = clean(request.form.get("purchase_mode"), 20)
        availability = clean(request.form.get("availability"), 30)
        brand = clean(request.form.get("brand"), 120) or None
        brand_id = get_or_create_brand(db, brand) if brand else None
        model_number = clean(request.form.get("model_number"), 80) or None
        sku = clean(request.form.get("sku"), 80) or None
        try:
            price = int(request.form["price"]) if request.form.get("price", "").strip() else None
        except ValueError:
            flash("Price must be a whole number in INR, or blank for quote-only pricing.", "error")
            return redirect(url_for("admin_products"))
        if purchase_mode not in {"direct", "quote", "both"}:
            abort(400, description="Unknown purchase mode.")
        if availability not in AVAILABILITY_LABELS:
            abort(400, description="Unknown availability.")
        if price is not None and price < 0:
            flash("Price cannot be negative.", "error")
            return redirect(url_for("admin_products"))
        if purchase_mode in {"direct", "both"} and (price is None or availability == "quote_only"):
            flash("Direct purchase requires a configured price and a non-quote-only availability.", "error")
            return redirect(url_for("admin_products"))
        published = request.form.get("is_published")
        if published not in {"0", "1"}:
            abort(400, description="Choose whether this product is published.")
        result = db.execute(
            """UPDATE products SET brand=?, brand_id=?, model_number=?, sku=?, price=?, availability=?,
               purchase_mode=?, is_published=?, updated_at=CURRENT_TIMESTAMP WHERE id=?""",
            (brand, brand_id, model_number, sku, price, availability, purchase_mode, int(published), product_id),
        )
        if result.rowcount != 1:
            abort(404)
        db.commit()
        flash("Product catalog settings saved.", "success")
        return redirect(url_for("admin_products"))

    products = fetch_product_rows(order_by="p.name COLLATE NOCASE")
    return render_template(
        "admin_products.html",
        products=products,
        availability_options=AVAILABILITY_LABELS,
        purchase_modes={"direct": "Direct purchase", "quote": "Request quote", "both": "Both"},
    )


@app.route("/admin/coupons", methods=["GET", "POST"])
def admin_coupons():
    auth_redirect = admin_required()
    if auth_redirect:
        return auth_redirect
    db = get_db()
    if request.method == "POST":
        code = clean(request.form.get("code"), 40).upper()
        discount_type = request.form.get("discount_type", "")
        is_active = request.form.get("is_active", "")
        try:
            discount_value = int(request.form.get("discount_value", ""))
            minimum_subtotal = int(request.form.get("minimum_subtotal", "0"))
            max_uses_value = request.form.get("max_uses", "").strip()
            max_uses = int(max_uses_value) if max_uses_value else None
        except ValueError:
            flash("Coupon amounts and usage limits must be whole numbers.", "error")
            return redirect(url_for("admin_coupons"))
        valid_code = re.fullmatch(r"[A-Z0-9][A-Z0-9_-]{1,39}", code)
        if (
            not valid_code
            or discount_type not in {"percent", "fixed"}
            or is_active not in {"0", "1"}
            or discount_value <= 0
            or (discount_type == "percent" and discount_value > 100)
            or minimum_subtotal < 0
            or (max_uses is not None and max_uses <= 0)
        ):
            flash("Check the coupon code, discount, minimum spend, usage limit, and status.", "error")
            return redirect(url_for("admin_coupons"))
        existing = db.execute("SELECT id FROM coupons WHERE code = ? COLLATE NOCASE", (code,)).fetchone()
        if existing:
            db.execute(
                """UPDATE coupons SET discount_type=?,discount_value=?,minimum_subtotal=?,
                   max_uses=?,is_active=? WHERE id=?""",
                (discount_type, discount_value, minimum_subtotal, max_uses, int(is_active), existing["id"]),
            )
        else:
            db.execute(
                """INSERT INTO coupons
                   (code,discount_type,discount_value,minimum_subtotal,max_uses,is_active)
                   VALUES (?,?,?,?,?,?)""",
                (code, discount_type, discount_value, minimum_subtotal, max_uses, int(is_active)),
            )
        db.commit()
        flash("Coupon saved.", "success")
        return redirect(url_for("admin_coupons"))
    coupons = db.execute("SELECT * FROM coupons ORDER BY code COLLATE NOCASE").fetchall()
    return render_template("admin_coupons.html", coupons=coupons)


@app.post("/admin/logout")
def admin_logout():
    session.clear()
    return redirect(url_for("admin_login"))


def is_allowed_public_url(value):
    return value.startswith("/static/") and not value.startswith("//") or bool(
        re.match(r"^https://[^/\s]+", value)
    )


def product_admin_values(body, existing=None):
    existing = existing or {}
    slug = clean(body.get("slug", existing.get("slug", "")), 120).casefold()
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        raise ValueError("Product slug must contain lowercase letters, numbers, and hyphens.")
    name = clean(body.get("name", existing.get("name", "")), 160)
    product_type = clean(body.get("product_type", existing.get("product_type", "")), 80)
    summary = clean(body.get("summary", existing.get("summary", "")), 500)
    description = clean(body.get("description", existing.get("description", "")), 5000)
    category_slug = clean(
        body.get("category_slug", existing.get("category_slug", "")), 80
    )
    category = get_db().execute(
        "SELECT id FROM categories WHERE slug=?", (category_slug,)
    ).fetchone()
    if not name or not product_type or not summary or not description or category is None:
        raise ValueError("Product name, type, summary, description, and a valid category are required.")
    brand = clean(body.get("brand", existing.get("brand", "")), 120)
    if "brand_id" in body:
        if body["brand_id"] is None:
            brand = ""
        else:
            try:
                brand_id = int(body["brand_id"])
            except (TypeError, ValueError):
                raise ValueError("brand_id must reference an existing brand.")
            brand_record = get_db().execute(
                "SELECT name FROM brands WHERE id=? AND is_active=1", (brand_id,)
            ).fetchone()
            if brand_record is None:
                raise ValueError("brand_id must reference an active brand.")
            brand = brand_record["name"]
    model_number = clean(body.get("model_number", existing.get("model_number", "")), 100)
    sku = clean(body.get("sku", existing.get("sku", "")), 100)
    warranty = clean(body.get("warranty", existing.get("warranty", "")), 500)
    purchase_mode = clean(
        body.get("purchase_mode", existing.get("purchase_mode", "")), 20
    )
    availability = clean(
        body.get("availability", existing.get("availability", "")), 30
    )
    price = body.get("price", existing.get("price"))
    if price == "":
        price = None
    if price is not None and (isinstance(price, bool) or not isinstance(price, int) or price < 0):
        raise ValueError("price must be a non-negative whole number or null.")
    published = body.get("is_published", existing.get("is_published", 1))
    if published in (True, 1, "1"):
        published = 1
    elif published in (False, 0, "0"):
        published = 0
    else:
        raise ValueError("is_published must be true or false.")
    if purchase_mode not in {"direct", "quote", "both"}:
        raise ValueError("purchase_mode must be direct, quote, or both.")
    if availability not in AVAILABILITY_LABELS:
        raise ValueError("availability is not supported.")
    if purchase_mode in {"direct", "both"} and (
        price is None or availability in {"quote_only", "out_of_stock"}
    ):
        raise ValueError("Direct purchase requires a price and an available product.")
    brand_id = get_or_create_brand(get_db(), brand) if brand else None
    return {
        "slug":slug,"name":name,"brand":brand or None,"brand_id":brand_id,
        "model_number":model_number or None,"sku":sku or None,
        "category_id":category["id"],"product_type":product_type,"summary":summary,
        "description":description,"price":price,"availability":availability,
        "purchase_mode":purchase_mode,"warranty":warranty,"is_published":published,
    }


def replace_product_relations(product_id, body):
    db = get_db()
    simple_relations = {
        "features": ("product_features", "content", 50, 500),
        "applications": ("product_applications", "content", 50, 500),
        "accessories": ("product_accessories", "content", 50, 300),
    }
    for key, (table, column, max_items, max_length) in simple_relations.items():
        if key not in body:
            continue
        items = body[key]
        if not isinstance(items, list) or len(items) > max_items or any(
            not isinstance(item, str) or not clean(item, max_length) for item in items
        ):
            raise ValueError(f"{key} must be a list of up to {max_items} non-empty strings.")
        db.execute(f"DELETE FROM {table} WHERE product_id=?", (product_id,))
        db.executemany(
            f"INSERT INTO {table} (product_id,{column},position) VALUES (?,?,?)",
            [(product_id,clean(item,max_length),position) for position,item in enumerate(items)],
        )

    collections = {
        "images": ("product_media", ("image_url","alt_text"), 12),
        "specifications": ("product_specs", ("label","value"), 50),
        "documents": ("product_documents", ("title","url","document_type"), 20),
        "faqs": ("product_faqs", ("question","answer"), 30),
    }
    for key, (table, columns, max_items) in collections.items():
        if key not in body:
            continue
        items = body[key]
        if not isinstance(items, list) or len(items) > max_items or any(
            not isinstance(item, dict) for item in items
        ):
            raise ValueError(f"{key} must be a list of up to {max_items} objects.")
        normalized = []
        for item in items:
            values = [clean(item.get(column), 1000 if key != "images" else 500) for column in columns]
            if any(not value for value in values):
                raise ValueError(f"Every {key} entry must include {', '.join(columns)}.")
            if key in {"images","documents"} and not is_allowed_public_url(values[0 if key == "images" else 1]):
                raise ValueError(f"{key} URLs must use HTTPS or a /static/ path.")
            if key == "documents" and len(values[2]) > 50:
                raise ValueError("Document type is too long.")
            normalized.append(values)
        db.execute(f"DELETE FROM {table} WHERE product_id=?", (product_id,))
        if normalized:
            placeholders = ",".join("?" for _ in range(len(columns) + 2))
            db.executemany(
                f"INSERT INTO {table} (product_id,{','.join(columns)},position) VALUES ({placeholders})",
                [
                    (product_id,*values,position)
                    for position,values in enumerate(normalized)
                ],
            )


@app.get("/api/v1/csrf-token")
def api_csrf_token():
    response = jsonify({"csrf_token": session.get("csrf_token", "")})
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/api/v1/categories")
def api_categories():
    rows = get_db().execute(
        """SELECT c.id,c.name,c.slug,COUNT(p.id) AS product_count
           FROM categories c LEFT JOIN products p
             ON p.category_id=c.id AND p.is_published=1
           GROUP BY c.id ORDER BY c.name COLLATE NOCASE"""
    ).fetchall()
    return jsonify({"items": [dict(row) for row in rows]})


@app.get("/api/v1/brands")
def api_brands():
    rows = get_db().execute(
        """SELECT b.id,b.name,b.slug,b.logo_url,b.website_url,COUNT(p.id) AS product_count
           FROM brands b LEFT JOIN products p
             ON p.brand_id=b.id AND p.is_published=1
           WHERE b.is_active=1 GROUP BY b.id ORDER BY b.name COLLATE NOCASE"""
    ).fetchall()
    return jsonify({"items": [dict(row) for row in rows]})


@app.get("/api/v1/products")
def api_products():
    db = get_db()
    try:
        limit = int(request.args.get("limit", "24"))
        offset = int(request.args.get("offset", "0"))
    except ValueError:
        abort(400, description="limit and offset must be whole numbers.")
    if not 1 <= limit <= 100 or offset < 0:
        abort(400, description="limit must be 1–100 and offset cannot be negative.")
    where = ["p.is_published=1"]
    params = []
    category = clean(request.args.get("category"), 80)
    brand = clean(request.args.get("brand"), 120)
    search = clean(request.args.get("q"), 100)
    if category:
        where.append("c.slug=?")
        params.append(category)
    if brand:
        where.append("(b.slug=? OR p.brand=?)")
        params.extend((brand, brand))
    if search:
        where.append("(p.name LIKE ? OR p.brand LIKE ? OR p.summary LIKE ? OR p.model_number LIKE ?)")
        pattern = f"%{search}%"
        params.extend((pattern, pattern, pattern, pattern))
    where_sql = " AND ".join(where)
    total = db.execute(
        """SELECT COUNT(*) FROM products p
           JOIN categories c ON c.id=p.category_id
           LEFT JOIN brands b ON b.id=p.brand_id WHERE """ + where_sql,
        params,
    ).fetchone()[0]
    product_rows = db.execute(
        """SELECT p.*,c.name AS category,c.slug AS category_slug,
                  b.name AS brand_name,b.slug AS brand_slug
           FROM products p JOIN categories c ON c.id=p.category_id
           LEFT JOIN brands b ON b.id=p.brand_id
           WHERE """ + where_sql + " ORDER BY p.name COLLATE NOCASE LIMIT ? OFFSET ?",
        tuple(params) + (limit, offset),
    ).fetchall()
    return jsonify(
        {
            "items": [api_product(product_from_row(row)) for row in product_rows],
            "total": total,
            "limit": limit,
            "offset": offset,
        }
    )


@app.get("/api/v1/products/<slug>")
def api_product_detail(slug):
    product = get_product_by_slug(slug, include_details=True)
    if product is None:
        abort(404, description="Product not found.")
    return jsonify(api_product(product, detailed=True))


@app.route("/api/v1/admin/products", methods=["GET", "POST"])
def api_admin_products():
    denied = api_require_admin()
    if denied:
        return denied
    db = get_db()
    if request.method == "GET":
        rows = fetch_product_rows(order_by="p.name COLLATE NOCASE")
        return jsonify({"items":[api_product(product, detailed=True) for product in rows]})
    body = api_body()
    try:
        db.execute("BEGIN IMMEDIATE")
        values = product_admin_values(body)
        cursor = db.execute(
            """INSERT INTO products
               (slug,name,brand,brand_id,model_number,sku,category_id,product_type,summary,
                description,price,availability,purchase_mode,warranty,is_published)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            tuple(values[key] for key in (
                "slug","name","brand","brand_id","model_number","sku","category_id",
                "product_type","summary","description","price","availability",
                "purchase_mode","warranty","is_published",
            )),
        )
        replace_product_relations(cursor.lastrowid, body)
        db.commit()
    except ValueError as error:
        db.rollback()
        abort(400, description=str(error))
    except sqlite3.IntegrityError:
        db.rollback()
        abort(409, description="A product with this slug or SKU already exists.")
    product = get_product_by_slug(values["slug"], published=False, include_details=True)
    return jsonify(api_product(product, detailed=True)), 201


@app.route("/api/v1/admin/products/<int:product_id>", methods=["GET", "PUT", "DELETE"])
def api_admin_product(product_id):
    denied = api_require_admin()
    if denied:
        return denied
    db = get_db()
    existing_row = db.execute(
        """SELECT p.*,c.slug AS category_slug FROM products p
           JOIN categories c ON c.id=p.category_id WHERE p.id=?""",
        (product_id,),
    ).fetchone()
    if existing_row is None:
        abort(404, description="Product not found.")
    if request.method == "GET":
        product = get_product_by_slug(existing_row["slug"], published=False, include_details=True)
        return jsonify(api_product(product, detailed=True))
    if request.method == "DELETE":
        db.execute(
            "UPDATE products SET is_published=0,updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (product_id,),
        )
        db.commit()
        return jsonify({"deleted":True,"product_id":product_id})
    body = api_body()
    try:
        db.execute("BEGIN IMMEDIATE")
        values = product_admin_values(body, dict(existing_row))
        db.execute(
            """UPDATE products SET slug=?,name=?,brand=?,brand_id=?,model_number=?,sku=?,
               category_id=?,product_type=?,summary=?,description=?,price=?,availability=?,
               purchase_mode=?,warranty=?,is_published=?,updated_at=CURRENT_TIMESTAMP WHERE id=?""",
            tuple(values[key] for key in (
                "slug","name","brand","brand_id","model_number","sku","category_id",
                "product_type","summary","description","price","availability",
                "purchase_mode","warranty","is_published",
            )) + (product_id,),
        )
        replace_product_relations(product_id, body)
        db.commit()
    except ValueError as error:
        db.rollback()
        abort(400, description=str(error))
    except sqlite3.IntegrityError:
        db.rollback()
        abort(409, description="A product with this slug or SKU already exists.")
    product = get_product_by_slug(values["slug"], published=False, include_details=True)
    return jsonify(api_product(product, detailed=True))


@app.route("/api/v1/admin/categories", methods=["GET", "POST"])
def api_admin_categories():
    denied = api_require_admin()
    if denied:
        return denied
    db = get_db()
    if request.method == "GET":
        rows = db.execute(
            """SELECT c.id,c.name,c.slug,COUNT(p.id) AS product_count FROM categories c
               LEFT JOIN products p ON p.category_id=c.id GROUP BY c.id ORDER BY c.name"""
        ).fetchall()
        return jsonify({"items":[dict(row) for row in rows]})
    body = api_body()
    name = clean(body.get("name"), 120)
    slug = clean(body.get("slug") or slugify(name), 100).casefold()
    if not name or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        abort(400, description="Provide a category name and a valid slug.")
    try:
        cursor = db.execute("INSERT INTO categories (name,slug) VALUES (?,?)", (name,slug))
        db.commit()
    except sqlite3.IntegrityError:
        abort(409, description="A category with this name or slug already exists.")
    return jsonify({"id":cursor.lastrowid,"name":name,"slug":slug}), 201


@app.route("/api/v1/admin/categories/<int:category_id>", methods=["PUT", "DELETE"])
def api_admin_category(category_id):
    denied = api_require_admin()
    if denied:
        return denied
    db = get_db()
    category = db.execute("SELECT * FROM categories WHERE id=?", (category_id,)).fetchone()
    if category is None:
        abort(404, description="Category not found.")
    if request.method == "DELETE":
        if db.execute("SELECT 1 FROM products WHERE category_id=? LIMIT 1", (category_id,)).fetchone():
            abort(409, description="Categories with products cannot be deleted.")
        db.execute("DELETE FROM categories WHERE id=?", (category_id,))
        db.commit()
        return jsonify({"deleted":True,"category_id":category_id})
    body = api_body()
    name = clean(body.get("name",category["name"]),120)
    slug = clean(body.get("slug",category["slug"]),100).casefold()
    if not name or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*",slug):
        abort(400, description="Provide a category name and a valid slug.")
    try:
        db.execute("UPDATE categories SET name=?,slug=? WHERE id=?",(name,slug,category_id))
        db.commit()
    except sqlite3.IntegrityError:
        abort(409, description="A category with this name or slug already exists.")
    return jsonify({"id":category_id,"name":name,"slug":slug})


@app.route("/api/v1/admin/brands", methods=["GET", "POST"])
def api_admin_brands():
    denied = api_require_admin()
    if denied:
        return denied
    db = get_db()
    if request.method == "GET":
        rows = db.execute("SELECT * FROM brands ORDER BY name COLLATE NOCASE").fetchall()
        return jsonify({"items":[dict(row) for row in rows]})
    body = api_body()
    name = clean(body.get("name"),120)
    slug = clean(body.get("slug") or slugify(name),100).casefold()
    logo_url = clean(body.get("logo_url"),500)
    website_url = clean(body.get("website_url"),500)
    if not name or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*",slug):
        abort(400, description="Provide a brand name and a valid slug.")
    if (logo_url and not is_allowed_public_url(logo_url)) or (
        website_url and not re.match(r"^https://[^/\s]+",website_url)
    ):
        abort(400, description="Brand assets and websites must use HTTPS or a /static/ path.")
    try:
        cursor = db.execute(
            "INSERT INTO brands (name,slug,logo_url,website_url) VALUES (?,?,?,?)",
            (name,slug,logo_url,website_url),
        )
        db.commit()
    except sqlite3.IntegrityError:
        abort(409, description="A brand with this name or slug already exists.")
    return jsonify({"id":cursor.lastrowid,"name":name,"slug":slug}), 201


@app.route("/api/v1/admin/brands/<int:brand_id>", methods=["PUT", "DELETE"])
def api_admin_brand(brand_id):
    denied = api_require_admin()
    if denied:
        return denied
    db = get_db()
    brand = db.execute("SELECT * FROM brands WHERE id=?", (brand_id,)).fetchone()
    if brand is None:
        abort(404, description="Brand not found.")
    if request.method == "DELETE":
        db.execute("UPDATE brands SET is_active=0 WHERE id=?", (brand_id,))
        db.commit()
        return jsonify({"deleted":True,"brand_id":brand_id})
    body = api_body()
    name = clean(body.get("name",brand["name"]),120)
    slug = clean(body.get("slug",brand["slug"]),100).casefold()
    logo_url = clean(body.get("logo_url",brand["logo_url"]),500)
    website_url = clean(body.get("website_url",brand["website_url"]),500)
    active = body.get("is_active",brand["is_active"])
    if active in (True,1,"1"):
        active = 1
    elif active in (False,0,"0"):
        active = 0
    else:
        abort(400, description="is_active must be true or false.")
    if not name or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*",slug):
        abort(400, description="Provide a brand name and a valid slug.")
    if (logo_url and not is_allowed_public_url(logo_url)) or (
        website_url and not re.match(r"^https://[^/\s]+",website_url)
    ):
        abort(400, description="Brand assets and websites must use HTTPS or a /static/ path.")
    try:
        db.execute(
            "UPDATE brands SET name=?,slug=?,logo_url=?,website_url=?,is_active=? WHERE id=?",
            (name,slug,logo_url,website_url,active,brand_id),
        )
        db.execute("UPDATE products SET brand=? WHERE brand_id=?",(name,brand_id))
        db.commit()
    except sqlite3.IntegrityError:
        abort(409, description="A brand with this name or slug already exists.")
    return jsonify({"id":brand_id,"name":name,"slug":slug,"is_active":active})


@app.route("/api/v1/admin/content", methods=["GET", "POST"])
def api_admin_content():
    denied = api_require_admin()
    if denied:
        return denied
    db = get_db()
    if request.method == "GET":
        rows = db.execute(
            "SELECT * FROM website_content ORDER BY content_type,position,id"
        ).fetchall()
        return jsonify({"items":[dict(row) for row in rows]})
    body = api_body()
    slug = clean(body.get("slug"),120).casefold()
    content_type = clean(body.get("content_type"),20)
    title = clean(body.get("title"),200)
    text = clean(body.get("body"),10000)
    published = body.get("is_published",False)
    position = body.get("position",0)
    if published in (True,1,"1"):
        published = 1
    elif published in (False,0,"0"):
        published = 0
    else:
        abort(400, description="is_published must be true or false.")
    if isinstance(position,bool) or not isinstance(position,int) or position < 0:
        abort(400, description="position must be a non-negative whole number.")
    if (
        not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*",slug)
        or content_type not in {"page","faq","resource","section"}
        or not title or (content_type=="faq" and not text)
    ):
        abort(400, description="Provide a valid slug, content type, title, and FAQ answer when applicable.")
    try:
        cursor = db.execute(
            """INSERT INTO website_content
               (slug,content_type,title,body,is_published,position) VALUES (?,?,?,?,?,?)""",
            (slug,content_type,title,text,published,position),
        )
        db.commit()
    except sqlite3.IntegrityError:
        db.rollback()
        abort(409, description="Website content already uses this slug.")
    row = db.execute("SELECT * FROM website_content WHERE id=?",(cursor.lastrowid,)).fetchone()
    return jsonify(dict(row)), 201


@app.route("/api/v1/admin/content/<int:content_id>", methods=["PUT", "DELETE"])
def api_admin_content_item(content_id):
    denied = api_require_admin()
    if denied:
        return denied
    db = get_db()
    current = db.execute("SELECT * FROM website_content WHERE id=?",(content_id,)).fetchone()
    if current is None:
        abort(404, description="Website content not found.")
    if request.method == "DELETE":
        db.execute("DELETE FROM website_content WHERE id=?",(content_id,))
        db.commit()
        return jsonify({"deleted":True,"content_id":content_id})
    body = api_body()
    slug = clean(body.get("slug",current["slug"]),120).casefold()
    content_type = clean(body.get("content_type",current["content_type"]),20)
    title = clean(body.get("title",current["title"]),200)
    text = clean(body.get("body",current["body"]),10000)
    published = body.get("is_published",current["is_published"])
    position = body.get("position",current["position"])
    if published in (True,1,"1"):
        published = 1
    elif published in (False,0,"0"):
        published = 0
    else:
        abort(400, description="is_published must be true or false.")
    if isinstance(position,bool) or not isinstance(position,int) or position < 0:
        abort(400, description="position must be a non-negative whole number.")
    if (
        not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*",slug)
        or content_type not in {"page","faq","resource","section"} or not title
        or (content_type=="faq" and not text)
    ):
        abort(400, description="Provide a valid slug, content type, title, and FAQ answer when applicable.")
    try:
        db.execute(
            """UPDATE website_content SET slug=?,content_type=?,title=?,body=?,
               is_published=?,position=?,updated_at=CURRENT_TIMESTAMP WHERE id=?""",
            (slug,content_type,title,text,published,position,content_id),
        )
        db.commit()
    except sqlite3.IntegrityError:
        db.rollback()
        abort(409, description="Website content already uses this slug.")
    return jsonify(dict(db.execute("SELECT * FROM website_content WHERE id=?",(content_id,)).fetchone()))


@app.route("/api/v1/admin/testimonials", methods=["GET", "POST"])
def api_admin_testimonials():
    denied = api_require_admin()
    if denied:
        return denied
    db = get_db()
    if request.method == "GET":
        rows = db.execute("SELECT * FROM testimonials ORDER BY id DESC").fetchall()
        return jsonify({"items":[dict(row) for row in rows]})
    body = api_body()
    quote = clean(body.get("quote"),3000)
    author = clean(body.get("author"),160)
    organization = clean(body.get("organization"),160)
    role = clean(body.get("role"),120)
    source = clean(body.get("source"),300)
    consent = body.get("consent_verified",False)
    published = body.get("is_published",False)
    if consent in (True,1,"1"):
        consent = 1
    elif consent in (False,0,"0"):
        consent = 0
    else:
        abort(400, description="consent_verified must be true or false.")
    if published in (True,1,"1"):
        published = 1
    elif published in (False,0,"0"):
        published = 0
    else:
        abort(400, description="is_published must be true or false.")
    if not quote or not author or (published and not consent):
        abort(400, description="A quote and author are required; publication requires verified consent.")
    cursor = db.execute(
        """INSERT INTO testimonials
           (quote,author,organization,role,source,consent_verified,is_published)
           VALUES (?,?,?,?,?,?,?)""",
        (quote,author,organization,role,source,consent,published),
    )
    db.commit()
    return jsonify(dict(db.execute("SELECT * FROM testimonials WHERE id=?",(cursor.lastrowid,)).fetchone())),201


@app.route("/api/v1/admin/testimonials/<int:testimonial_id>", methods=["PUT", "DELETE"])
def api_admin_testimonial(testimonial_id):
    denied = api_require_admin()
    if denied:
        return denied
    db = get_db()
    current = db.execute("SELECT * FROM testimonials WHERE id=?",(testimonial_id,)).fetchone()
    if current is None:
        abort(404, description="Testimonial not found.")
    if request.method == "DELETE":
        db.execute("DELETE FROM testimonials WHERE id=?",(testimonial_id,))
        db.commit()
        return jsonify({"deleted":True,"testimonial_id":testimonial_id})
    body = api_body()
    consent = body.get("consent_verified",current["consent_verified"])
    published = body.get("is_published",current["is_published"])
    if consent in (True,1,"1"):
        consent = 1
    elif consent in (False,0,"0"):
        consent = 0
    else:
        abort(400, description="consent_verified must be true or false.")
    if published in (True,1,"1"):
        published = 1
    elif published in (False,0,"0"):
        published = 0
    else:
        abort(400, description="is_published must be true or false.")
    quote = clean(body.get("quote",current["quote"]),3000)
    author = clean(body.get("author",current["author"]),160)
    if not quote or not author or (published and not consent):
        abort(400, description="A quote and author are required; publication requires verified consent.")
    db.execute(
        """UPDATE testimonials SET quote=?,author=?,organization=?,role=?,source=?,
           consent_verified=?,is_published=? WHERE id=?""",
        (
            quote,author,clean(body.get("organization",current["organization"]),160),
            clean(body.get("role",current["role"]),120),clean(body.get("source",current["source"]),300),
            consent,published,testimonial_id,
        ),
    )
    db.commit()
    return jsonify(dict(db.execute("SELECT * FROM testimonials WHERE id=?",(testimonial_id,)).fetchone()))


@app.route("/api/v1/admin/settings", methods=["GET", "PUT"])
def api_admin_settings():
    denied = api_require_admin()
    if denied:
        return denied
    db = get_db()
    if request.method == "GET":
        rows = db.execute("SELECT setting_key,setting_value,is_public,updated_at FROM site_settings").fetchall()
        return jsonify({"items":[dict(row) for row in rows]})
    body = api_body()
    settings = body.get("settings")
    allowed_keys = {"site_name","contact_email","contact_phone","company_name","support_email"}
    if not isinstance(settings,list) or len(settings)>30:
        abort(400, description="settings must be a list of at most 30 setting objects.")
    normalized = []
    for item in settings:
        if not isinstance(item,dict):
            abort(400, description="Each setting must be a JSON object.")
        key = clean(item.get("key"),80)
        value = clean(item.get("value"),500)
        public = item.get("is_public",False)
        if public in (True,1,"1"):
            public = 1
        elif public in (False,0,"0"):
            public = 0
        else:
            abort(400, description="is_public must be true or false.")
        if key not in allowed_keys:
            abort(400, description="This setting key is not editable through the site API.")
        if key in {"contact_email","support_email"} and value and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+",value):
            abort(400, description=f"{key} must be a valid email address.")
        normalized.append((key,value,public))
    for key,value,public in normalized:
        db.execute(
            """INSERT INTO site_settings (setting_key,setting_value,is_public)
               VALUES (?,?,?) ON CONFLICT(setting_key) DO UPDATE SET
               setting_value=excluded.setting_value,is_public=excluded.is_public,
               updated_at=CURRENT_TIMESTAMP""",
            (key,value,public),
        )
    db.commit()
    rows = db.execute("SELECT setting_key,setting_value,is_public,updated_at FROM site_settings").fetchall()
    return jsonify({"items":[dict(row) for row in rows]})


@app.route("/api/v1/admin/users", methods=["GET", "POST"])
def api_admin_users():
    denied = api_require_admin()
    if denied:
        return denied
    db = get_db()
    if request.method == "GET":
        rows = db.execute(
            """SELECT u.id,u.email,u.display_name,u.role,u.is_active,u.created_at,
                      u.last_login_at,c.id AS customer_id
               FROM users u LEFT JOIN customers c ON c.user_id=u.id ORDER BY u.id DESC"""
        ).fetchall()
        return jsonify({"items":[dict(row) for row in rows]})
    body = api_body()
    name = clean(body.get("name"),160)
    email = clean(body.get("email"),160).lower()
    password = body.get("password","")
    if (
        not valid_contact(name,email,"provided")
        or not isinstance(password,str) or not 12<=len(password)<=256
    ):
        abort(400, description="Provide a name, valid email, and password between 12 and 256 characters.")
    password_hash = generate_password_hash(password)
    try:
        user_cursor = db.execute(
            "INSERT INTO users (email,password_hash,display_name,role) VALUES (?,?,?,'customer')",
            (email,password_hash,name),
        )
        customer_cursor = db.execute(
            "INSERT INTO customers (name,email,password_hash,user_id) VALUES (?,?,?,?)",
            (name,email,password_hash,user_cursor.lastrowid),
        )
        db.commit()
    except sqlite3.IntegrityError:
        db.rollback()
        abort(409, description="An account already uses this email.")
    return jsonify(
        {"id":user_cursor.lastrowid,"customer_id":customer_cursor.lastrowid,"name":name,"email":email}
    ),201


@app.route("/api/v1/admin/users/<int:user_id>", methods=["PUT", "DELETE"])
def api_admin_user(user_id):
    denied = api_require_admin()
    if denied:
        return denied
    db = get_db()
    user = db.execute("SELECT * FROM users WHERE id=? AND role='customer'",(user_id,)).fetchone()
    if user is None:
        abort(404, description="Customer user not found.")
    if request.method == "DELETE":
        active = 0
        password = None
    else:
        body = api_body()
        active = body.get("is_active",user["is_active"])
        if active in (True,1,"1"):
            active = 1
        elif active in (False,0,"0"):
            active = 0
        else:
            abort(400, description="is_active must be true or false.")
        password = body.get("password")
        if password is not None and (not isinstance(password,str) or not 12<=len(password)<=256):
            abort(400, description="A reset password must be between 12 and 256 characters.")
    if password is not None:
        db.execute(
            "UPDATE users SET is_active=?,password_hash=? WHERE id=?",
            (active,generate_password_hash(password),user_id),
        )
        db.execute(
            "UPDATE customers SET password_hash=? WHERE user_id=?",
            (generate_password_hash(password),user_id),
        )
    else:
        db.execute("UPDATE users SET is_active=? WHERE id=?",(active,user_id))
    db.commit()
    return jsonify({"id":user_id,"is_active":active})


@app.route("/api/v1/admin/admin-users", methods=["GET", "POST"])
def api_admin_administrators():
    denied = api_require_admin()
    if denied:
        return denied
    db = get_db()
    if request.method == "GET":
        rows = db.execute(
            "SELECT id,username,is_active,created_at,last_login_at FROM admin_users ORDER BY username"
        ).fetchall()
        return jsonify({"items":[dict(row) for row in rows]})
    body = api_body()
    username = clean(body.get("username"),80)
    password = body.get("password","")
    if (
        not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{2,79}",username)
        or not isinstance(password,str) or not 12<=len(password)<=256
    ):
        abort(400, description="Use a 3–80 character username and password of 12–256 characters.")
    try:
        cursor = db.execute(
            "INSERT INTO admin_users (username,password_hash) VALUES (?,?)",
            (username,generate_password_hash(password)),
        )
        db.commit()
    except sqlite3.IntegrityError:
        db.rollback()
        abort(409, description="That administrator username is already in use.")
    return jsonify({"id":cursor.lastrowid,"username":username,"is_active":True}),201


@app.route("/api/v1/admin/admin-users/<int:admin_id>", methods=["PUT", "DELETE"])
def api_admin_administrator(admin_id):
    denied = api_require_admin()
    if denied:
        return denied
    db = get_db()
    admin = db.execute("SELECT * FROM admin_users WHERE id=?",(admin_id,)).fetchone()
    if admin is None:
        abort(404, description="Administrator not found.")
    body = {} if request.method=="DELETE" else api_body()
    is_active = 0 if request.method=="DELETE" else body.get("is_active",admin["is_active"])
    if is_active in (True,1,"1"):
        is_active = 1
    elif is_active in (False,0,"0"):
        is_active = 0
    else:
        abort(400, description="is_active must be true or false.")
    password = body.get("password")
    if password is not None and (not isinstance(password,str) or not 12<=len(password)<=256):
        abort(400, description="A reset password must be between 12 and 256 characters.")
    if not is_active:
        if admin_id == session.get("admin_user_id"):
            abort(409, description="You cannot deactivate the administrator currently signed in.")
        active_count = db.execute("SELECT COUNT(*) FROM admin_users WHERE is_active=1").fetchone()[0]
        if active_count <= 1:
            abort(409, description="At least one active administrator must remain.")
    username = clean(body.get("username",admin["username"]),80)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{2,79}",username):
        abort(400, description="Use a 3–80 character username.")
    try:
        if password:
            db.execute(
                "UPDATE admin_users SET username=?,password_hash=?,is_active=? WHERE id=?",
                (username,generate_password_hash(password),is_active,admin_id),
            )
        else:
            db.execute(
                "UPDATE admin_users SET username=?,is_active=? WHERE id=?",
                (username,is_active,admin_id),
            )
        db.commit()
    except sqlite3.IntegrityError:
        db.rollback()
        abort(409, description="That administrator username is already in use.")
    if admin_id == session.get("admin_user_id") and password:
        session.clear()
        return jsonify({"id":admin_id,"username":username,"is_active":is_active,"reauthenticate":True})
    return jsonify({"id":admin_id,"username":username,"is_active":is_active})


@app.get("/api/v1/admin/quotes")
def api_admin_quote_list():
    denied = api_require_admin()
    if denied:
        return denied
    rows = get_db().execute(
        """SELECT id,enquiry_id,name,email,phone,organisation,product,quantity,status,
                  created_at FROM quotes ORDER BY id DESC LIMIT 200"""
    ).fetchall()
    return jsonify({"items":[dict(row) for row in rows]})


@app.patch("/api/v1/admin/quotes/<int:quote_id>")
def api_admin_quote_update(quote_id):
    denied = api_require_admin()
    if denied:
        return denied
    body = api_body()
    db = get_db()
    quote = db.execute("SELECT * FROM quotes WHERE id=?",(quote_id,)).fetchone()
    if quote is None:
        abort(404, description="Quote enquiry not found.")
    status = body.get("status",quote["status"])
    note = clean(body.get("note"),4000)
    if status not in QUOTE_STATUSES:
        abort(400, description="Unknown quote enquiry status.")
    if status != quote["status"]:
        db.execute("UPDATE quotes SET status=? WHERE id=?",(status,quote_id))
        db.execute(
            """INSERT INTO quote_history
               (quote_id,event_type,details,from_status,to_status)
               VALUES (?,'Status updated','Status changed by admin.',?,?)""",
            (quote_id,quote["status"],status),
        )
    if note:
        db.execute("INSERT INTO quote_notes (quote_id,note) VALUES (?,?)",(quote_id,note))
        db.execute(
            """INSERT INTO quote_history (quote_id,event_type,details)
               VALUES (?,'Internal note added','An internal note was added through the API.')""",
            (quote_id,),
        )
    db.commit()
    return jsonify({"id":quote_id,"status":status,"note_saved":bool(note)})


@app.get("/api/v1/admin/service-tickets")
def api_admin_service_ticket_list():
    denied = api_require_admin()
    if denied:
        return denied
    status = clean(request.args.get("status"),40)
    service_type = clean(request.args.get("service_type"),40)
    if status and status not in SERVICE_STATUSES:
        abort(400, description="Unknown service ticket status.")
    if service_type and service_type not in SERVICE_TYPES:
        abort(400, description="Unknown service type.")
    conditions,params = [],[]
    if status:
        conditions.append("status=?"); params.append(status)
    if service_type:
        conditions.append("service_type=?"); params.append(service_type)
    where = " WHERE " + " AND ".join(conditions) if conditions else ""
    rows = get_db().execute(
        """SELECT id,ticket_id,service_type,name,email,phone,clinic_name,equipment,brand,
                  model_number,serial_number,priority,status,created_at
           FROM service_requests""" + where + " ORDER BY id DESC LIMIT 200",
        params,
    ).fetchall()
    return jsonify({"items":[dict(row) for row in rows]})


@app.patch("/api/v1/admin/service-tickets/<int:ticket_id>")
def api_admin_service_ticket_update(ticket_id):
    denied = api_require_admin()
    if denied:
        return denied
    body = api_body()
    db = get_db()
    ticket = db.execute("SELECT * FROM service_requests WHERE id=?",(ticket_id,)).fetchone()
    if ticket is None:
        abort(404, description="Service ticket not found.")
    status = body.get("status",ticket["status"])
    note = clean(body.get("note"),2000)
    if status not in SERVICE_STATUSES:
        abort(400, description="Unknown service ticket status.")
    if status != ticket["status"]:
        db.execute("UPDATE service_requests SET status=? WHERE id=?",(status,ticket_id))
        db.execute(
            """INSERT INTO service_request_history
               (service_request_id,event_type,details,from_status,to_status)
               VALUES (?,'Status updated','Status changed through the API.',?,?)""",
            (ticket_id,ticket["status"],status),
        )
    if note:
        db.execute(
            "INSERT INTO service_request_notes (service_request_id,note) VALUES (?,?)",
            (ticket_id,note),
        )
        db.execute(
            """INSERT INTO service_request_history
               (service_request_id,event_type,details)
               VALUES (?,'Internal note added','A private note was added through the API.')""",
            (ticket_id,),
        )
    db.commit()
    return jsonify({"id":ticket_id,"ticket_id":ticket["ticket_id"],"status":status,"note_saved":bool(note)})


@app.get("/api/v1/admin/orders")
def api_admin_order_list():
    denied = api_require_admin()
    if denied:
        return denied
    rows = get_db().execute(
        """SELECT id,order_number,customer_id,name,email,status,payment_status,total_amount,
                  currency,created_at FROM orders ORDER BY id DESC LIMIT 200"""
    ).fetchall()
    return jsonify({"items":[dict(row) for row in rows]})


@app.get("/api/v1/admin/payments")
def api_admin_payment_list():
    denied = api_require_admin()
    if denied:
        return denied
    rows = get_db().execute(
        """SELECT p.id,p.order_id,o.order_number,p.provider,p.provider_order_id,
                  p.provider_payment_id,p.amount,p.currency,p.status,p.signature_verified,p.created_at
           FROM payments p JOIN orders o ON o.id=p.order_id ORDER BY p.id DESC LIMIT 200"""
    ).fetchall()
    return jsonify({"items":[dict(row) for row in rows]})


@app.post("/api/v1/auth/register")
def api_register():
    body = api_body()
    name = clean(body.get("name"), 160)
    email = clean(body.get("email"), 160).lower()
    password = body.get("password", "")
    if not valid_contact(name, email, "provided") or not isinstance(password, str) or not 12 <= len(password) <= 256:
        abort(400, description="Provide a name, valid email, and password between 12 and 256 characters.")
    db = get_db()
    if db.execute("SELECT 1 FROM users WHERE email=? COLLATE NOCASE", (email,)).fetchone():
        abort(409, description="An account already uses this email.")
    password_hash = generate_password_hash(password)
    try:
        user_cursor = db.execute(
            "INSERT INTO users (email,password_hash,display_name,role) VALUES (?,?,?,'customer')",
            (email, password_hash, name),
        )
        customer_cursor = db.execute(
            "INSERT INTO customers (name,email,password_hash,user_id) VALUES (?,?,?,?)",
            (name, email, password_hash, user_cursor.lastrowid),
        )
        db.commit()
    except sqlite3.IntegrityError:
        db.rollback()
        abort(409, description="An account already uses this email.")
    establish_customer_session(customer_cursor.lastrowid, user_cursor.lastrowid)
    return jsonify({"user": {"id": user_cursor.lastrowid, "name": name, "email": email}}), 201


@app.post("/api/v1/auth/login")
def api_login():
    body = api_body()
    email = clean(body.get("email"), 160).lower()
    password = body.get("password", "")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or not isinstance(password, str):
        abort(400, description="Provide a valid email address and password.")
    user = get_db().execute(
        """SELECT id,email,password_hash,display_name,is_active FROM users
           WHERE email=? COLLATE NOCASE AND role='customer'""",
        (email,),
    ).fetchone()
    customer = get_db().execute(
        "SELECT id FROM customers WHERE user_id=?", (user["id"],)
    ).fetchone() if user else None
    if (
        user is None or not user["is_active"] or customer is None
        or not check_password_hash(user["password_hash"], password)
    ):
        abort(401, description="The email or password was not accepted.")
    get_db().execute("UPDATE users SET last_login_at=CURRENT_TIMESTAMP WHERE id=?", (user["id"],))
    get_db().commit()
    establish_customer_session(customer["id"], user["id"])
    return jsonify({"user": {"id": user["id"], "name": user["display_name"], "email": user["email"]}})


@app.post("/api/v1/auth/logout")
def api_logout():
    session.pop("customer_id", None)
    session.pop("user_id", None)
    return jsonify({"logged_out": True})


@app.get("/api/v1/me")
def api_me():
    customer = api_current_customer()
    if customer is None:
        return jsonify({"user": None})
    return jsonify(
        {"user": {"id": customer["user_id"], "name": customer["display_name"], "email": customer["email"]}}
    )


@app.post("/api/v1/auth/admin/login")
def api_admin_login():
    body = api_body()
    username = clean(body.get("username"), 80)
    password = body.get("password", "")
    admin = get_db().execute(
        """SELECT id,username,password_hash,is_active FROM admin_users
           WHERE username=? COLLATE NOCASE""",
        (username,),
    ).fetchone()
    if (
        admin is None or not admin["is_active"] or not isinstance(password, str)
        or not check_password_hash(admin["password_hash"], password)
    ):
        abort(401, description="The administrator username or password was not accepted.")
    get_db().execute(
        "UPDATE admin_users SET last_login_at=CURRENT_TIMESTAMP WHERE id=?", (admin["id"],)
    )
    get_db().commit()
    session.clear()
    session["admin_authenticated"] = True
    session["admin_user_id"] = admin["id"]
    session["csrf_token"] = secrets.token_urlsafe(32)
    return jsonify({"admin": {"id": admin["id"], "username": admin["username"]}})


@app.get("/api/v1/settings")
def api_public_settings():
    settings = {
        row["setting_key"]: row["setting_value"]
        for row in get_db().execute(
            "SELECT setting_key,setting_value FROM site_settings WHERE is_public=1"
        ).fetchall()
    }
    return jsonify(settings)


@app.get("/api/v1/content")
def api_public_content():
    content_type = clean(request.args.get("type"), 20)
    if content_type and content_type not in {"page", "faq", "resource", "section"}:
        abort(400, description="Unknown content type.")
    where = "WHERE is_published=1"
    params = []
    if content_type:
        where += " AND content_type=?"
        params.append(content_type)
    rows = get_db().execute(
        f"""SELECT slug,content_type,title,body,position,updated_at
            FROM website_content {where} ORDER BY position,id""",
        params,
    ).fetchall()
    return jsonify({"items": [dict(row) for row in rows]})


@app.post("/api/v1/quotes")
def api_create_quote():
    body = api_body()
    customer_data = body.get("customer", {})
    if not isinstance(customer_data, dict):
        abort(400, description="customer must be a JSON object.")
    name = clean(customer_data.get("name"), 160)
    email = clean(customer_data.get("email"), 160).lower()
    phone = clean(customer_data.get("phone"), 40)
    organisation = clean(customer_data.get("organisation"), 160)
    city = clean(customer_data.get("city"), 100)
    state = clean(customer_data.get("state"), 100)
    preferred_contact = clean(customer_data.get("preferred_contact"), 20) or "Email"
    message = clean(body.get("message"), 2000)
    items = body.get("items", [])
    if not isinstance(items, list) or len(items) > 20:
        abort(400, description="items must be a list of at most 20 products.")
    if (
        not valid_contact(name, email, phone)
        or not re.fullmatch(r"[+()\d .-]{6,40}", phone)
        or preferred_contact not in PREFERRED_CONTACT_METHODS
    ):
        abort(400, description="Provide valid customer contact details and a preferred contact method.")
    quote_items = []
    seen = set()
    for item in items:
        if not isinstance(item, dict):
            abort(400, description="Each quote item must be a JSON object.")
        slug = clean(item.get("product_slug"), 120)
        product = find_quotable_product(slug) if slug else None
        try:
            quantity = int(item.get("quantity", 0))
        except (TypeError, ValueError):
            quantity = 0
        if product is None or not 1 <= quantity <= 500:
            abort(400, description="Each item needs a quotable product and quantity from 1 to 500.")
        if slug in seen:
            abort(400, description="Each product may appear once; combine duplicate quantities.")
        seen.add(slug)
        quote_items.append(
            {
                "product_id": product["id"],
                "name": product["name"],
                "model": clean(item.get("model_number"), 80) or product["model_number"] or "",
                "quantity": quantity,
            }
        )
    if not quote_items and not message:
        abort(400, description="Add a product or describe the equipment or solution you are looking for.")
    customer = api_current_customer()
    customer_id = customer["customer_id"] if customer else None
    enquiry_id = generate_enquiry_id()
    product_summary = ", ".join(item["name"] for item in quote_items) or "General enquiry"
    quantity_total = sum(item["quantity"] for item in quote_items) or 1
    db = get_db()
    cursor = db.execute(
        """INSERT INTO quotes
           (enquiry_id,name,email,phone,organisation,city,state,preferred_contact,product,
            quantity,message,status,customer_id)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,'New',?)""",
        (
            enquiry_id,name,email,phone,organisation,city,state,preferred_contact,
            product_summary,quantity_total,message,customer_id,
        ),
    )
    db.executemany(
        """INSERT INTO quote_items
           (quote_id,product_id,product_name,model_number,quantity,position)
           VALUES (?,?,?,?,?,?)""",
        [
            (cursor.lastrowid,item["product_id"],item["name"],item["model"],item["quantity"],position)
            for position,item in enumerate(quote_items)
        ],
    )
    db.execute(
        """INSERT INTO quote_history (quote_id,event_type,details,to_status)
           VALUES (?,'Submitted','Enquiry received through the API.','New')""",
        (cursor.lastrowid,),
    )
    db.commit()
    notification_status = "not_configured"
    try:
        notification_status = (
            "sent" if send_quote_notifications(
                {
                    "enquiry_id":enquiry_id,"name":name,"email":email,"phone":phone,
                    "organisation":organisation,"city":city,"state":state,
                    "preferred_contact":preferred_contact,"message":message,
                },
                quote_items,
            ) else "not_configured"
        )
    except (OSError, smtplib.SMTPException, ValueError):
        logger.exception("Quote notification delivery failed for %s", enquiry_id)
        notification_status = "failed"
    return jsonify(
        {"enquiry_id":enquiry_id,"status":"New","notification_status":notification_status}
    ), 201


@app.get("/api/v1/cart")
def api_get_cart():
    products, subtotal = get_cart_products()
    return jsonify(
        {"items":products,"subtotal":subtotal,"coupon_code":get_cart_coupon_code()}
    )


@app.post("/api/v1/cart/items")
def api_add_cart_item():
    body = api_body()
    slug = clean(body.get("slug"), 120)
    try:
        quantity = int(body.get("quantity", 1))
    except (TypeError, ValueError):
        abort(400, description="quantity must be a whole number.")
    if not 1 <= quantity <= 100:
        abort(400, description="quantity must be between 1 and 100.")
    product = get_product_by_slug(slug)
    if (
        product is None or not product["purchase"] or product["price"] is None
        or product["availability"] in {"out_of_stock", "quote_only"}
    ):
        abort(409, description="This product is not available for direct purchase.")
    items = get_cart_items()
    if items.get(slug, 0) + quantity > 100:
        abort(400, description="A maximum of 100 units per product can be placed in the cart.")
    items[slug] = items.get(slug, 0) + quantity
    persist_cart_items(items)
    products, subtotal = get_cart_products()
    return jsonify({"items":products,"subtotal":subtotal}), 201


@app.route("/api/v1/cart/items/<slug>", methods=["PUT", "DELETE"])
def api_update_cart_item(slug):
    items = get_cart_items()
    if slug not in items:
        abort(404, description="Cart item not found.")
    if request.method == "DELETE":
        items.pop(slug)
    else:
        body = api_body()
        try:
            quantity = int(body.get("quantity", 0))
        except (TypeError, ValueError):
            abort(400, description="quantity must be a whole number.")
        if not 1 <= quantity <= 100:
            abort(400, description="quantity must be between 1 and 100.")
        items[slug] = quantity
    persist_cart_items(items)
    products, subtotal = get_cart_products()
    return jsonify({"items":products,"subtotal":subtotal})


@app.delete("/api/v1/cart")
def api_clear_cart():
    clear_cart()
    return jsonify({"items":[],"subtotal":0})


@app.get("/api/v1/orders")
def api_customer_orders():
    customer = api_current_customer()
    if customer is None:
        abort(401, description="Customer sign-in is required.")
    orders = get_db().execute(
        """SELECT order_number,status,payment_status,total_amount,currency,created_at
           FROM orders WHERE customer_id=? ORDER BY id DESC LIMIT 100""",
        (customer["customer_id"],),
    ).fetchall()
    return jsonify({"items":[dict(order) for order in orders]})


if __name__ == "__main__":
    app.run(
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "5000")),
        debug=os.environ.get("FLASK_DEBUG") == "1",
    )
