import os
import re
import sqlite3
import tempfile
import unittest
import hashlib
import hmac
import json
import xml.etree.ElementTree as ET
from io import BytesIO
from contextlib import closing
from pathlib import Path
from html.parser import HTMLParser
from urllib.parse import urlsplit
from unittest.mock import patch

import app as website


class StorefrontTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "test.db"
        self.original_service_upload_folder = website.SERVICE_UPLOAD_FOLDER
        website.SERVICE_UPLOAD_FOLDER = Path(self.temp_dir.name) / "service_uploads"
        website.DATABASE = self.database_path
        website.app.config.update(TESTING=True, SECRET_KEY="test-secret")
        self.environment = patch.dict(os.environ, {"ADMIN_PASSWORD": "test-admin-password"})
        self.environment.start()
        self.client = website.app.test_client()
        with self.client.session_transaction() as browser_session:
            browser_session["csrf_token"] = "test-csrf-token"
        migration_tests = {
            "test_existing_service_requests_migrate_to_ticket_records",
            "test_legacy_orders_are_preserved_by_additive_migration",
            "test_existing_quote_schema_migrates_without_losing_records",
        }
        if self._testMethodName not in migration_tests:
            self.client.get("/")
            self.seed_test_catalog()

    def seed_test_catalog(self):
        categories = (
            ("Treatment centres", "treatment-centres"),
            ("Digital dentistry", "digital-dentistry"),
            ("Sterilisation", "sterilisation"),
            ("Small equipment", "small-equipment"),
            ("Imaging", "imaging"),
            ("Practice systems", "practice-systems"),
        )
        products = (
            ("aura-dental-chair", "Aura Dental Chair", "treatment-centres", "Dental chair", 850000, "quote"),
            ("orion-intraoral-scanner", "Orion Intraoral Scanner", "digital-dentistry", "Intraoral scanner", None, "quote"),
            ("pulse-autoclave", "Pulse Tabletop Autoclave", "sterilisation", "Autoclave", 125000, "direct"),
            ("halo-curing-light", "Halo Curing Light", "small-equipment", "Curing light", 32000, "direct"),
            ("nova-portable-x-ray", "NOVA Portable X-Ray", "imaging", "Portable X-ray", 100000, "direct"),
            ("aero-oil-free-compressor", "Aero Oil-Free Compressor", "practice-systems", "Compressor", None, "quote"),
        )
        with closing(sqlite3.connect(self.database_path)) as db:
            db.execute("PRAGMA foreign_keys=ON")
            for name, slug in categories:
                db.execute(
                    "INSERT OR IGNORE INTO categories (name,slug) VALUES (?,?)",
                    (name, slug),
                )
            for slug, name, category_slug, product_type, price, purchase_mode in products:
                category_id = db.execute(
                    "SELECT id FROM categories WHERE slug=?", (category_slug,)
                ).fetchone()[0]
                db.execute(
                    """INSERT OR REPLACE INTO products
                       (slug,name,category_id,product_type,summary,description,price,
                        availability,purchase_mode,warranty,is_published)
                       VALUES (?,?,?,?,?,?,?,'in_stock',?,'Test fixture only',1)""",
                    (
                        slug,
                        name,
                        category_id,
                        product_type,
                        f"Test fixture for {name}.",
                        f"Test-only product fixture for the {name} workflow.",
                        price,
                        purchase_mode,
                    ),
                )
                product_id = db.execute(
                    "SELECT id FROM products WHERE slug=?", (slug,)
                ).fetchone()[0]
                db.execute(
                    """INSERT OR IGNORE INTO product_specs
                       (product_id,label,value,position) VALUES (?,?,?,0)""",
                    (product_id, "Test fixture", "Not production data"),
                )
                db.execute(
                    """INSERT OR IGNORE INTO product_media
                       (product_id,image_url,alt_text,position) VALUES (?,?,?,0)""",
                    (
                        product_id,
                        "https://5.imimg.com/data4/MM/HD/MY-3840630/vein-detector.jpg",
                        f"Test fixture image for {name}",
                    ),
                )
            db.commit()

    def tearDown(self):
        self.environment.stop()
        website.SERVICE_UPLOAD_FOLDER = self.original_service_upload_folder
        self.temp_dir.cleanup()

    def post_form(self, path, values):
        with self.client.session_transaction() as browser_session:
            csrf_token = browser_session["csrf_token"]
        return self.client.post(path, data={"csrf_token": csrf_token, **values}, follow_redirects=True)

    def register_customer(self, email="asha@example.com"):
        return self.post_form(
            "/account",
            {
                "action": "register",
                "name": "Asha Rao",
                "email": email,
                "password": "correct-horse-battery",
            },
        )

    def login_admin(self):
        with self.client.session_transaction() as browser_session:
            browser_session.clear()
            browser_session["csrf_token"] = "test-csrf-token"
        return self.post_form("/admin", {"password": "test-admin-password"})

    def checkout_values(self):
        return {
            "phone": "+91 99999 99999",
            "shipping_name": "Asha Rao",
            "shipping_address": "12 Clinic Road",
            "shipping_city": "Pune",
            "shipping_state": "Maharashtra",
            "shipping_postal_code": "411001",
            "shipping_country": "India",
            "billing_same": "1",
        }

    def api_request(self, method, path, body=None, token=None):
        token = token or self.client.get("/api/v1/csrf-token").get_json()["csrf_token"]
        return self.client.open(
            path,
            method=method,
            json=body,
            headers={"X-CSRF-Token": token},
        )

    def api_admin_login(self):
        return self.api_request(
            "POST",
            "/api/v1/auth/admin/login",
            {"username": "admin", "password": "test-admin-password"},
        )

    def internal_links(self, html):
        class LinkParser(HTMLParser):
            def __init__(self):
                super().__init__()
                self.hrefs = []

            def handle_starttag(self, tag, attrs):
                if tag == "a":
                    href = dict(attrs).get("href", "")
                    if href.startswith("/") and not href.startswith("//"):
                        self.hrefs.append(href)

        parser = LinkParser()
        parser.feed(html)
        return parser.hrefs

    def test_api_catalog_filters_and_json_csrf_errors(self):
        categories = self.client.get("/api/v1/categories")
        self.assertEqual(categories.status_code, 200)
        self.assertIn("sterilisation", [item["slug"] for item in categories.get_json()["items"]])

        products = self.client.get("/api/v1/products?category=sterilisation&limit=1")
        self.assertEqual(products.status_code, 200)
        self.assertEqual(products.get_json()["total"], 1)
        self.assertEqual(len(products.get_json()["items"]), 1)
        product = self.client.get("/api/v1/products/pulse-autoclave")
        self.assertEqual(product.status_code, 200)
        self.assertIn("specifications", product.get_json())

        rejected = self.client.post(
            "/api/v1/cart/items", json={"slug": "pulse-autoclave", "quantity": 1}
        )
        self.assertEqual(rejected.status_code, 400)
        self.assertEqual(rejected.get_json()["error"], "Bad Request")
        added = self.api_request(
            "POST", "/api/v1/cart/items", {"slug": "pulse-autoclave", "quantity": 2}
        )
        self.assertEqual(added.status_code, 201)
        self.assertEqual(added.get_json()["items"][0]["quantity"], 2)
        with closing(sqlite3.connect(self.database_path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM carts").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT quantity FROM cart_items").fetchone()[0], 2)

    def test_api_customer_auth_and_account_scoped_orders(self):
        guest_cart = self.api_request(
            "POST", "/api/v1/cart/items", {"slug": "pulse-autoclave", "quantity": 2}
        )
        self.assertEqual(guest_cart.status_code, 201)
        response = self.api_request(
            "POST",
            "/api/v1/auth/register",
            {
                "name": "Asha Rao",
                "email": "asha@example.com",
                "password": "correct-horse-battery",
            },
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.get_json()["user"]["email"], "asha@example.com")
        self.assertEqual(self.client.get("/api/v1/me").get_json()["user"]["name"], "Asha Rao")
        self.assertEqual(self.client.get("/api/v1/orders").status_code, 200)

        with closing(sqlite3.connect(self.database_path)) as db:
            user = db.execute(
                "SELECT password_hash FROM users WHERE email='asha@example.com'"
            ).fetchone()
            customer = db.execute(
                "SELECT password_hash,user_id FROM customers WHERE email='asha@example.com'"
            ).fetchone()
            self.assertNotEqual(user[0], "correct-horse-battery")
            self.assertEqual(user[0], customer[0])
            self.assertIsNotNone(customer[1])
            self.assertEqual(
                db.execute(
                    """SELECT c.customer_id,ci.quantity FROM carts c
                       JOIN cart_items ci ON ci.cart_id=c.id"""
                ).fetchone(),
                (customer[1], 2),
            )

        self.api_request("POST", "/api/v1/auth/logout", {})
        self.assertIsNone(self.client.get("/api/v1/me").get_json()["user"])
        self.assertEqual(self.client.get("/api/v1/orders").status_code, 401)
        login = self.api_request(
            "POST",
            "/api/v1/auth/login",
            {"email": "asha@example.com", "password": "correct-horse-battery"},
        )
        self.assertEqual(login.status_code, 200)
        self.assertEqual(login.get_json()["user"]["email"], "asha@example.com")

    def test_api_quote_persistence_and_admin_status_history(self):
        denied = self.client.get("/api/v1/admin/quotes")
        self.assertEqual(denied.status_code, 401)

        created = self.api_request(
            "POST",
            "/api/v1/quotes",
            {
                "customer": {
                    "name": "Asha Rao",
                    "email": "asha@example.com",
                    "phone": "+91 99999 99999",
                    "organisation": "Asha Dental Clinic",
                    "city": "Pune",
                    "state": "Maharashtra",
                    "preferred_contact": "Email",
                },
                "items": [{"product_slug": "orion-intraoral-scanner", "quantity": 2}],
                "message": "Please share a quotation.",
            },
        )
        self.assertEqual(created.status_code, 201)
        enquiry_id = created.get_json()["enquiry_id"]
        with closing(sqlite3.connect(self.database_path)) as db:
            quote_id, status = db.execute(
                "SELECT id,status FROM quotes WHERE enquiry_id=?", (enquiry_id,)
            ).fetchone()
            self.assertEqual(status, "New")
            self.assertEqual(
                db.execute(
                    "SELECT product_name,quantity FROM quote_items WHERE quote_id=?",
                    (quote_id,),
                ).fetchone(),
                ("Orion Intraoral Scanner", 2),
            )

        login = self.api_admin_login()
        self.assertEqual(login.status_code, 200)
        updated = self.api_request(
            "PATCH",
            f"/api/v1/admin/quotes/{quote_id}",
            {"status": "Quotation Sent", "note": "Sent quote to clinic."},
        )
        self.assertEqual(updated.status_code, 200)
        self.assertTrue(updated.get_json()["note_saved"])
        with closing(sqlite3.connect(self.database_path)) as db:
            self.assertEqual(
                db.execute("SELECT status FROM quotes WHERE id=?", (quote_id,)).fetchone()[0],
                "Quotation Sent",
            )
            self.assertEqual(
                db.execute("SELECT note FROM quote_notes WHERE quote_id=?", (quote_id,)).fetchone()[0],
                "Sent quote to clinic.",
            )
            self.assertEqual(
                db.execute(
                    "SELECT COUNT(*) FROM quote_history WHERE quote_id=?", (quote_id,)
                ).fetchone()[0],
                3,
            )

    def test_api_admin_crud_enforces_consent_and_public_settings_allowlist(self):
        self.assertEqual(self.api_admin_login().status_code, 200)

        product = self.api_request(
            "POST",
            "/api/v1/admin/products",
            {
                "slug": "api-test-sterilizer",
                "name": "API Test Sterilizer",
                "category_slug": "sterilisation",
                "product_type": "Autoclave",
                "summary": "A test product summary.",
                "description": "A test product description.",
                "availability": "quote_only",
                "purchase_mode": "quote",
                "features": ["Cycle monitoring"],
                "specifications": [{"label": "Capacity", "value": "18 L"}],
            },
        )
        self.assertEqual(product.status_code, 201)
        product_id = product.get_json()["id"]
        details = self.client.get("/api/v1/products/api-test-sterilizer")
        self.assertEqual(details.status_code, 200)
        self.assertEqual(details.get_json()["features"], ["Cycle monitoring"])
        self.assertEqual(details.get_json()["specifications"][0]["value"], "18 L")
        deleted = self.api_request("DELETE", f"/api/v1/admin/products/{product_id}")
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(self.client.get("/api/v1/products/api-test-sterilizer").status_code, 404)

        invalid_testimonial = self.api_request(
            "POST",
            "/api/v1/admin/testimonials",
            {"quote": "A quote", "author": "A customer", "is_published": True},
        )
        self.assertEqual(invalid_testimonial.status_code, 400)
        testimonial = self.api_request(
            "POST",
            "/api/v1/admin/testimonials",
            {
                "quote": "A verified customer quote.",
                "author": "Asha Rao",
                "consent_verified": True,
                "is_published": True,
            },
        )
        self.assertEqual(testimonial.status_code, 201)
        self.assertEqual(testimonial.get_json()["is_published"], 1)

        blocked_setting = self.api_request(
            "PUT",
            "/api/v1/admin/settings",
            {"settings": [{"key": "RAZORPAY_KEY_SECRET", "value": "should-not-save"}]},
        )
        self.assertEqual(blocked_setting.status_code, 400)
        public_setting = self.api_request(
            "PUT",
            "/api/v1/admin/settings",
            {"settings": [{"key": "contact_email", "value": "help@example.com", "is_public": True}]},
        )
        self.assertEqual(public_setting.status_code, 200)
        self.assertEqual(
            self.client.get("/api/v1/settings").get_json()["contact_email"],
            "help@example.com",
        )
        with closing(sqlite3.connect(self.database_path)) as db:
            self.assertIsNone(
                db.execute(
                    "SELECT setting_value FROM site_settings WHERE setting_key='RAZORPAY_KEY_SECRET'"
                ).fetchone()
            )

    def test_seo_metadata_clean_category_urls_robots_and_sitemap(self):
        home = self.client.get("/")
        category = self.client.get("/products/category/sterilisation")
        filtered_category = self.client.get("/products?category=sterilisation")
        product = self.client.get("/products/pulse-autoclave")

        self.assertIn(b'<meta name="description"', home.data)
        self.assertIn(b'Technomax Corporation', home.data)
        self.assertIn(b'<title>Sterilisation \xe2\x80\x94 Technomax Corporation', category.data)
        self.assertIn(
            b'<link rel="canonical" href="http://localhost/products/category/sterilisation">',
            category.data,
        )
        self.assertIn(b'content="noindex,follow"', filtered_category.data)
        self.assertIn(b'"@type": "Product"', product.data)
        self.assertIn(b'"@type": "BreadcrumbList"', product.data)
        self.assertIn(b'content="noindex,nofollow"', self.client.get("/cart").data)
        self.assertIn(b'content="noindex,nofollow"', self.client.get("/admin").data)
        self.assertEqual(self.client.get("/products/category/not-a-category").status_code, 404)

        with patch.dict(os.environ, {"SITE_URL": "https://shop.example"}):
            canonical_product = self.client.get("/products/pulse-autoclave")
        self.assertIn(
            b'<link rel="canonical" href="https://shop.example/products/pulse-autoclave">',
            canonical_product.data,
        )
        robots = self.client.get("/robots.txt")
        self.assertEqual(robots.status_code, 200)
        self.assertIn(b"Disallow: /api/", robots.data)
        self.assertIn(b"Sitemap: http://localhost/sitemap.xml", robots.data)
        sitemap = self.client.get("/sitemap.xml")
        self.assertEqual(sitemap.status_code, 200)
        root = ET.fromstring(sitemap.data)
        namespace = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
        locations = [
            node.text
            for node in root.findall("sm:url/sm:loc", namespace)
        ]
        self.assertIn("http://localhost/products/category/sterilisation", locations)
        self.assertIn("http://localhost/products/pulse-autoclave", locations)
        self.assertIn("http://localhost/contact", locations)
        self.assertIn("http://localhost/services/repair", locations)

    def test_catalog_search_and_product_not_found(self):
        response = self.client.get("/products?q=autoclave")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Pulse Tabletop Autoclave", response.data)
        self.assertNotIn(b"Aura Dental Chair", response.data)
        self.assertEqual(self.client.get("/products/not-a-product").status_code, 404)
        self.assertEqual(website.inr(285000), "₹2,85,000")

    def test_shared_design_components_render_on_public_pages(self):
        home = self.client.get("/")
        catalog = self.client.get("/products")
        self.assertEqual(home.status_code, 200)
        self.assertIn(b"equipment-mega-menu", home.data)
        self.assertIn(b"Skip to content", home.data)
        self.assertIn(b"ui-button--primary", home.data)
        self.assertEqual(catalog.status_code, 200)
        self.assertEqual(catalog.data.count(b"product-card__badge"), 9)
        self.assertEqual(catalog.data.count(b"ui-badge--quote product-card__badge"), 9)

    def test_admin_workspace_uses_private_navigation_and_requires_authentication(self):
        login_page = self.client.get("/admin")
        self.assertEqual(login_page.status_code, 200)
        self.assertIn(b"admin-shell-header", login_page.data)
        self.assertIn(b"ADMIN CONSOLE", login_page.data)
        self.assertNotIn(b"Main navigation", login_page.data)
        self.assertNotIn(b"Admin navigation", login_page.data)
        self.assertNotIn(b'class="menu-toggle"', login_page.data)
        self.assertNotIn(b"Sign out", login_page.data)
        self.assertNotIn(b'class="site-footer"', login_page.data)

        protected_paths = (
            "/admin/dashboard",
            "/admin/service-tickets",
            "/admin/service-tickets/1",
            "/admin/service-tickets/1/attachment",
            "/admin/orders/1",
            "/admin/quotes",
            "/admin/quotes/1",
            "/admin/quotes/export.csv",
            "/admin/products",
            "/admin/coupons",
        )
        for path in protected_paths:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 302)
                self.assertEqual(response.headers["Location"], "/admin")

        self.login_admin()
        dashboard = self.client.get("/admin/dashboard")
        self.assertEqual(dashboard.status_code, 200)
        self.assertIn(b"admin-primary-nav", dashboard.data)
        self.assertIn(b"ADMIN CONSOLE", dashboard.data)
        self.assertIn(b'href="/admin/dashboard#admin-order-list"', dashboard.data)
        self.assertNotIn(b"Dental &amp; medical equipment, thoughtfully selected.", dashboard.data)
        self.assertNotIn(b'class="site-footer"', dashboard.data)

    def test_database_filters_and_dynamic_product_purchase_options(self):
        filtered = self.client.get("/products?category=sterilisation&view=list")
        self.assertEqual(filtered.status_code, 200)
        self.assertIn(b"Pulse Tabletop Autoclave", filtered.data)
        self.assertNotIn(b"Aura Dental Chair", filtered.data)
        self.assertIn(b"catalog-grid--list", filtered.data)

        direct_product = self.client.get("/products/pulse-autoclave")
        self.assertEqual(direct_product.status_code, 200)
        self.assertIn(b"Add to cart", direct_product.data)
        self.assertNotIn(b'class="button button-accent" href="/request-quote?product=Pulse+Tabletop+Autoclave"', direct_product.data)

        quote_product = self.client.get("/products/orion-intraoral-scanner")
        self.assertEqual(quote_product.status_code, 200)
        self.assertIn(b'class="button button-accent" href="/request-quote?product=orion-intraoral-scanner"', quote_product.data)
        self.assertNotIn(b"Add to cart", quote_product.data)

    def test_catalog_pagination_preserves_active_filters(self):
        self.client.get("/")
        with closing(sqlite3.connect(self.database_path)) as db:
            category_id = db.execute(
                "SELECT id FROM categories WHERE slug = ?", ("sterilisation",)
            ).fetchone()[0]
            db.executemany(
                """INSERT INTO products
                   (slug,name,category_id,product_type,summary,description,availability,purchase_mode,price)
                   VALUES (?,?,?,'Autoclave','Sample autoclave listing','Sample description',
                           'in_stock','direct',1000)""",
                [
                    (f"test-autoclave-{index}", f"Test Autoclave {index}", category_id)
                    for index in range(9)
                ],
            )
            db.commit()

        response = self.client.get(
            "/products?category=sterilisation&q=autoclave&page=2&sort=name_asc"
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Page 2 of 2", response.data)
        self.assertIn(b"/products/category/sterilisation", response.data)
        self.assertIn(b"page=1", response.data)

    def test_cart_add_update_and_remove(self):
        added = self.post_form("/cart/add/pulse-autoclave", {"quantity": "2"})
        self.assertEqual(added.status_code, 200)
        self.assertIn(b"Pulse Tabletop Autoclave", added.data)
        self.assertIn(b"2", added.data)

        updated = self.post_form(
            "/cart/update/pulse-autoclave",
            {"action": "update", "quantity": "3"},
        )
        self.assertEqual(updated.status_code, 200)
        self.assertIn(b"3", updated.data)

        removed = self.post_form("/cart/update/pulse-autoclave", {"action": "remove"})
        self.assertEqual(removed.status_code, 200)
        self.assertIn(b"Your cart is ready", removed.data)

    def test_admin_product_settings_are_validated_and_persisted(self):
        self.client.get("/")
        with closing(sqlite3.connect(self.database_path)) as db:
            product_id = db.execute(
                "SELECT id FROM products WHERE slug = ?", ("pulse-autoclave",)
            ).fetchone()[0]

        with self.client.session_transaction() as browser_session:
            browser_session.clear()
            browser_session["csrf_token"] = "test-csrf-token"
        login = self.post_form("/admin", {"password": "test-admin-password"})
        self.assertIn(b"Requests,", login.data)

        invalid = self.post_form(
            "/admin/products",
            {
                "product_id": str(product_id),
                "brand": "Verified Brand",
                "model_number": "P-100",
                "sku": "P-100-IN",
                "price": "",
                "purchase_mode": "direct",
                "availability": "in_stock",
                "is_published": "1",
            },
        )
        self.assertIn(b"Direct purchase requires", invalid.data)
        with closing(sqlite3.connect(self.database_path)) as db:
            self.assertIsNone(
                db.execute("SELECT brand FROM products WHERE id = ?", (product_id,)).fetchone()[0]
            )

        saved = self.post_form(
            "/admin/products",
            {
                "product_id": str(product_id),
                "brand": "Verified Brand",
                "model_number": "P-100",
                "sku": "P-100-IN",
                "price": "120000",
                "purchase_mode": "direct",
                "availability": "in_stock",
                "is_published": "1",
            },
        )
        self.assertIn(b"Product catalog settings saved", saved.data)
        with closing(sqlite3.connect(self.database_path)) as db:
            self.assertEqual(
                db.execute(
                    "SELECT brand,model_number,sku,price,purchase_mode FROM products WHERE id = ?",
                    (product_id,),
                ).fetchone(),
                ("Verified Brand", "P-100", "P-100-IN", 120000, "direct"),
            )

    def test_homepage_navigation_destinations_are_available(self):
        response = self.client.get("/")
        self.assertIn(b'action="/products"', response.data)
        self.assertIn(b'href="/account"', response.data)
        self.assertIn(b'href="/cart"', response.data)
        self.assertIn(b'href="/contact"', response.data)
        self.assertNotIn(b'mailto:hello@example.com', response.data)
        contact = self.client.get("/contact")
        self.assertEqual(contact.status_code, 200)
        self.assertIn(b"Equipment &amp; quotations", contact.data)
        self.assertIn(b'href="/services/technical-support"', contact.data)
        account = self.client.get("/account")
        self.assertEqual(account.status_code, 200)
        self.assertIn(b"CREATE ACCOUNT", account.data)
        self.assertEqual(self.client.get("/cart").status_code, 200)
        self.assertIn(b"Your cart is ready", self.client.get("/cart").data)

    def test_tmcorp_catalog_company_pages_and_legacy_redirects(self):
        home = self.client.get("/")
        self.assertEqual(home.status_code, 200)
        self.assertIn(b"Technomax Corporation", home.data)
        self.assertIn(b"Established in 1996", home.data)
        self.assertIn(b"/static/assets/technomax-logo.png", home.data)
        self.assertNotIn(b"images.unsplash.com", home.data)

        product = self.client.get("/products/cvein-vein-viewer")
        self.assertEqual(product.status_code, 200)
        self.assertIn(b"Cvein Vein Viewer", product.data)
        self.assertIn(b"TM CORP PRODUCT LISTING", product.data)
        self.assertIn(b"Request a quote", product.data)
        self.assertNotIn(b"Add to cart", product.data)
        self.assertGreaterEqual(product.data.count(b'data-gallery-src='), 3)
        self.assertIn(b"Product video from TMCorp listing", product.data)

        for path in ("/about", "/infrastructure", "/quality", "/clientele", "/gallery", "/resources"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)
        self.assertEqual(self.client.get("/profile.html").status_code, 301)
        self.assertEqual(
            self.client.get("/vein-finder.html").headers["Location"],
            "/products/category/vein-finder",
        )
        rvg_category = self.client.get("/products/category/rvg-sensor")
        self.assertEqual(rvg_category.status_code, 200)
        self.assertIn(b"workshop-based dental RVG sensor repair", rvg_category.data)
        self.assertIn(b"https://www.tmcorp.in/rvg-sensor.html", rvg_category.data)
        rvg_product = self.client.get("/products/dental-rvg-repair-service")
        self.assertEqual(rvg_product.status_code, 200)
        self.assertIn(b"https://www.youtube.com/watch?v=ibvOgfxfQuk", rvg_product.data)

        catalog = json.loads(
            (Path(website.ROOT) / "data" / "tmcorp_catalog.json").read_text(encoding="utf-8")
        )
        self.assertEqual(len(catalog["categories"]), 15)
        self.assertEqual(len(catalog["products"]), 31)
        gallery = self.client.get("/gallery")
        self.assertEqual(gallery.status_code, 200)
        with closing(sqlite3.connect(self.database_path)) as db:
            gallery_image_count = db.execute(
                """SELECT COUNT(*) FROM product_media pm
                   JOIN products p ON p.id=pm.product_id WHERE p.is_published=1"""
            ).fetchone()[0]
        self.assertEqual(gallery.data.count(b'data-gallery-image'), gallery_image_count)
        source_slugs = [item["slug"] for item in catalog["products"]]
        with closing(sqlite3.connect(self.database_path)) as db:
            placeholders = ",".join("?" for _ in source_slugs)
            imported = db.execute(
                f"SELECT COUNT(*) FROM products WHERE slug IN ({placeholders}) "
                "AND is_published=1 AND purchase_mode='quote'",
                source_slugs,
            ).fetchone()[0]
        self.assertEqual(imported, len(source_slugs))

    def test_tmcorp_pages_categories_products_and_navigation_links_resolve(self):
        catalog = json.loads(
            (Path(website.ROOT) / "data" / "tmcorp_catalog.json").read_text(encoding="utf-8")
        )
        page_paths = [
            "/",
            "/products",
            "/services",
            "/contact",
            "/about",
            "/quality",
            "/infrastructure",
            "/clientele",
            "/gallery",
            "/resources",
            "/request-quote",
            "/quote-cart",
            "/cart",
            "/account",
        ]
        page_paths.extend(
            f"/products/category/{category['slug']}"
            for category in catalog["categories"]
        )
        page_paths.extend(
            f"/products/{product['slug']}"
            for product in catalog["products"]
        )
        page_paths.extend(
            f"/services/{service_type}"
            for service_type in website.SERVICE_TYPES
        )

        links = set()
        for path in page_paths:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertLess(response.status_code, 400, response.get_data(as_text=True)[:300])
                links.update(self.internal_links(response.get_data(as_text=True)))

        for href in sorted(links):
            target = urlsplit(href)
            path = target.path or "/"
            with self.subTest(link=href):
                response = self.client.get(path, query_string=target.query)
                self.assertLess(response.status_code, 400, response.get_data(as_text=True)[:300])

        home = self.client.get("/").get_data(as_text=True)
        self.assertIn("Shop products", home)
        self.assertIn("Explore services", home)
        self.assertIn('href="/contact"', home)

    def test_quote_and_service_requests_are_persisted(self):
        quote = self.post_form(
            "/request-quote",
            {
                "name": "Asha Rao",
                "email": "asha@example.com",
                "phone": "9999999999",
                "product": "Aura Dental Chair",
                "quantity": "2",
                "message": "Planning a treatment room",
            },
        )
        service = self.post_form(
            "/support",
            {
                "name": "Asha Rao",
                "email": "asha@example.com",
                "phone": "9999999999",
                "equipment": "Aura Dental Chair",
                "location": "Pune",
                "issue": "Chair controls are not responding",
            },
        )
        self.assertEqual(quote.status_code, 200)
        self.assertIn(b"Enquiry received", quote.data)
        self.assertRegex(quote.data.decode(), r"NQ-\d{8}-[A-Z0-9_-]{16}")
        self.assertEqual(service.status_code, 200)
        self.assertIn(b"service request is recorded", service.data)
        with closing(sqlite3.connect(self.database_path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM quotes").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM quote_items").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM service_requests").fetchone()[0], 1)

    def test_service_pages_repair_ticket_and_private_attachment_workflow(self):
        overview = self.client.get("/services")
        self.assertEqual(overview.status_code, 200)
        for service_type in website.SERVICE_TYPES:
            response = self.client.get(f"/services/{service_type}")
            self.assertEqual(response.status_code, 200, service_type)
        self.assertEqual(self.client.get("/services/unknown").status_code, 404)

        submitted = self.post_form(
            "/services/repair",
            {
                "name": "Asha Rao",
                "clinic_name": "Asha Dental",
                "email": "asha@example.com",
                "phone": "9999999999",
                "location": "Pune, Maharashtra",
                "equipment_category": "Dental Equipment",
                "brand": "Sample brand",
                "model_number": "DC-100",
                "serial_number": "SN-100",
                "purchase_date": "2024-01-15",
                "preferred_method": "On-site service",
                "description": "Chair controls intermittently stop responding.",
                "attachment": (BytesIO(b"\x89PNG\r\n\x1a\n"), "chair.png", "image/png"),
            },
        )
        self.assertEqual(submitted.status_code, 200)
        self.assertIn(b"service request is recorded", submitted.data)
        match = re.search(rb"NST-\d{8}-[A-F0-9]{32}", submitted.data)
        self.assertIsNotNone(match)
        ticket_reference = match.group().decode()
        with closing(sqlite3.connect(self.database_path)) as db:
            db.row_factory = sqlite3.Row
            ticket = db.execute(
                "SELECT * FROM service_requests WHERE ticket_id=?", (ticket_reference,)
            ).fetchone()
            self.assertEqual(ticket["service_type"], "repair")
            self.assertEqual(ticket["status"], "New")
            self.assertEqual(ticket["serial_number"], "SN-100")
            self.assertTrue((website.SERVICE_UPLOAD_FOLDER / ticket["attachment_key"]).is_file())
            ticket_id = ticket["id"]

        unauthorized = self.client.get(f"/admin/service-tickets/{ticket_id}/attachment")
        self.assertEqual(unauthorized.status_code, 302)
        self.login_admin()
        downloaded = self.client.get(f"/admin/service-tickets/{ticket_id}/attachment")
        self.assertEqual(downloaded.status_code, 200)
        self.assertEqual(downloaded.data, b"\x89PNG\r\n\x1a\n")
        self.assertEqual(downloaded.headers["X-Content-Type-Options"], "nosniff")
        downloaded.close()

        detail = self.client.get(f"/admin/service-tickets/{ticket_id}")
        self.assertEqual(detail.status_code, 200)
        self.assertIn(ticket_reference.encode(), detail.data)
        self.assertIn(b"Private attachment", detail.data)
        self.assertEqual(
            self.post_form(
                f"/admin/service-tickets/{ticket_id}",
                {"action": "status", "status": "Assigned"},
            ).status_code,
            200,
        )
        self.post_form(
            f"/admin/service-tickets/{ticket_id}",
            {"action": "note", "note": "Check supplier coverage before arranging a visit."},
        )
        filtered = self.client.get(
            "/admin/service-tickets?status=Assigned&service_type=repair&q=NST-"
        )
        self.assertEqual(filtered.status_code, 200)
        self.assertIn(ticket_reference.encode(), filtered.data)
        with closing(sqlite3.connect(self.database_path)) as db:
            self.assertEqual(
                db.execute("SELECT status FROM service_requests WHERE id=?", (ticket_id,)).fetchone()[0],
                "Assigned",
            )
            self.assertEqual(
                db.execute(
                    "SELECT COUNT(*) FROM service_request_notes WHERE service_request_id=?",
                    (ticket_id,),
                ).fetchone()[0],
                1,
            )
            self.assertEqual(
                db.execute(
                    "SELECT COUNT(*) FROM service_request_history WHERE service_request_id=?",
                    (ticket_id,),
                ).fetchone()[0],
                3,
            )

    def test_service_intake_validation_and_technical_support_fields(self):
        invalid = self.post_form(
            "/services/technical-support",
            {
                "name": "Asha Rao",
                "clinic_name": "Asha Dental",
                "email": "asha@example.com",
                "phone": "9999999999",
                "location": "Pune",
                "equipment_category": "Dental Equipment",
                "brand": "Sample brand",
                "model_number": "X-1",
                "preferred_method": "Remote support",
                "issue_type": "Unknown issue",
                "priority": "Urgent",
                "description": "The scanner cannot connect to the workstation.",
            },
        )
        self.assertEqual(invalid.status_code, 200)
        self.assertIn(b"Choose a valid technical issue type and priority", invalid.data)
        with closing(sqlite3.connect(self.database_path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM service_requests").fetchone()[0], 0)

        valid = self.post_form(
            "/services/technical-support",
            {
                "name": "Asha Rao",
                "clinic_name": "Asha Dental",
                "email": "asha@example.com",
                "phone": "9999999999",
                "location": "Pune",
                "equipment_category": "Dental Equipment",
                "brand": "Sample brand",
                "model_number": "X-1",
                "preferred_method": "Remote support",
                "issue_type": "Connectivity",
                "priority": "Urgent",
                "description": "The scanner cannot connect to the workstation.",
            },
        )
        self.assertEqual(valid.status_code, 200)
        with closing(sqlite3.connect(self.database_path)) as db:
            self.assertEqual(
                db.execute(
                    "SELECT issue_type,priority FROM service_requests"
                ).fetchone(),
                ("Connectivity", "Urgent"),
            )

    def test_service_repair_rejects_mismatched_attachment_signature(self):
        response = self.post_form(
            "/services/repair",
            {
                "name": "Asha Rao",
                "clinic_name": "Asha Dental",
                "email": "asha@example.com",
                "phone": "9999999999",
                "location": "Pune",
                "equipment_category": "Dental Equipment",
                "brand": "Sample brand",
                "model_number": "DC-100",
                "preferred_method": "Either",
                "description": "Chair controls intermittently stop responding.",
                "attachment": (BytesIO(b"not a PDF document"), "attachment.pdf", "application/pdf"),
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Attach a valid JPEG, PNG, WebP image, or PDF document", response.data)
        with closing(sqlite3.connect(self.database_path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM service_requests").fetchone()[0], 0)

    def test_existing_service_requests_migrate_to_ticket_records(self):
        with closing(sqlite3.connect(self.database_path)) as db:
            db.execute(
                """CREATE TABLE service_requests (
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   name TEXT NOT NULL,email TEXT NOT NULL,phone TEXT NOT NULL,
                   equipment TEXT NOT NULL,issue TEXT NOT NULL,location TEXT NOT NULL,
                   status TEXT NOT NULL DEFAULT 'New',
                   created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )"""
            )
            db.execute(
                """INSERT INTO service_requests
                   (name,email,phone,equipment,issue,location,status)
                   VALUES ('Legacy Contact','legacy@example.com','9999999999','Old chair',
                           'Chair needs service','Pune','Scheduled')"""
            )
            db.commit()

        self.assertEqual(self.client.get("/services").status_code, 200)
        with closing(sqlite3.connect(self.database_path)) as db:
            migrated = db.execute(
                """SELECT ticket_id,service_type,clinic_name,description,status
                   FROM service_requests WHERE id=1"""
            ).fetchone()
            self.assertRegex(migrated[0], r"NST-\d{8}-[A-F0-9]{32}")
            self.assertEqual(migrated[1:], ("technical-support", "Pune", "Chair needs service", "Assigned"))
            self.assertEqual(
                db.execute(
                    "SELECT event_type,to_status FROM service_request_history WHERE service_request_id=1"
                ).fetchone(),
                ("Imported", "Assigned"),
            )

    def test_purchase_enquiry_and_admin_status_update(self):
        result = self.post_form(
            "/purchase/aura-dental-chair",
            {
            },
        )
        self.assertEqual(result.status_code, 200)
        self.assertIn(b"Aura Dental Chair", result.data)
        with closing(sqlite3.connect(self.database_path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM orders").fetchone()[0], 0)

        with self.client.session_transaction() as browser_session:
            browser_session.clear()
            browser_session["csrf_token"] = "test-csrf-token"
        login = self.post_form("/admin", {"password": "test-admin-password"})
        self.assertIn(b"Requests,", login.data)
        with closing(sqlite3.connect(self.database_path)) as db:
            db.execute(
                """INSERT INTO orders (name,email,phone,address,product,quantity,unit_price)
                   VALUES ('Legacy Contact','legacy@example.com','9999999999','Pune','Old item',1,1000)"""
            )
            db.commit()
        detail = self.client.get("/admin/orders/1")
        self.assertEqual(detail.status_code, 200)
        self.assertIn(b"Legacy Contact", detail.data)
        update = self.post_form(
            "/admin/dashboard",
            {"entity": "order", "record_id": "1", "status": "Confirmed"},
        )
        self.assertEqual(update.status_code, 200)
        with closing(sqlite3.connect(self.database_path)) as db:
            self.assertEqual(db.execute("SELECT status FROM orders WHERE id = 1").fetchone()[0], "Confirmed")

    def test_customer_orders_are_scoped_to_the_authenticated_account(self):
        self.register_customer()
        with closing(sqlite3.connect(self.database_path)) as db:
            customer_id = db.execute("SELECT id FROM customers WHERE email = ?", ("asha@example.com",)).fetchone()[0]
            db.execute(
                """INSERT INTO orders
                   (name,email,phone,address,product,quantity,unit_price,order_number,customer_id,total_amount)
                   VALUES ('Asha Rao','asha@example.com','9999999999','Pune','Autoclave',1,500,
                           'NM-20260101-PRIVATEORDER',?,500)""",
                (customer_id,),
            )
            db.commit()
        history = self.client.get("/account")
        self.assertIn(b"NM-20260101-PRIVATEORDER", history.data)
        self.post_form("/account/logout", {})
        self.register_customer("other@example.com")
        self.assertEqual(self.client.get("/orders/NM-20260101-PRIVATEORDER").status_code, 404)

    def test_checkout_is_disabled_and_never_records_an_order_without_payment_credentials(self):
        with patch.dict(
            os.environ,
            {"RAZORPAY_KEY_ID": "", "RAZORPAY_KEY_SECRET": "", "STORE_LIVE": "1"},
        ):
            self.post_form("/cart/add/pulse-autoclave", {"quantity": "1"})
            self.register_customer()
            checkout = self.client.get("/checkout")
            self.assertIn(b"Online payments are not enabled", checkout.data)
            self.assertIn(b"disabled", checkout.data)
            response = self.post_form("/checkout/create-payment", self.checkout_values())
            self.assertIn(b"Online payments are not enabled", response.data)
        with closing(sqlite3.connect(self.database_path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM orders").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM order_items").fetchone()[0], 0)

    def test_payment_requires_valid_signature_and_captured_gateway_status(self):
        gateway_credentials = {
            "RAZORPAY_KEY_ID": "rzp_test_public",
            "RAZORPAY_KEY_SECRET": "rzp_test_private",
            "STORE_LIVE": "1",
        }
        with patch.dict(os.environ, gateway_credentials):
            self.post_form("/cart/add/pulse-autoclave", {"quantity": "1"})
            self.register_customer()
            with patch.object(website, "create_razorpay_order", return_value="order_test123"):
                payment_page = self.post_form("/checkout/create-payment", self.checkout_values())
            self.assertEqual(payment_page.status_code, 200)
            self.assertIn(b"Pay securely with Razorpay", payment_page.data)
            with closing(sqlite3.connect(self.database_path)) as db:
                order_number, amount = db.execute(
                    "SELECT order_number,total_amount FROM orders"
                ).fetchone()
            payment_id = "pay_test123456"
            signature = hmac.new(
                gateway_credentials["RAZORPAY_KEY_SECRET"].encode(),
                f"order_test123|{payment_id}".encode(),
                hashlib.sha256,
            ).hexdigest()

            forged = self.post_form(
                "/checkout/verify",
                {
                    "order_number": order_number,
                    "razorpay_order_id": "order_test123",
                    "razorpay_payment_id": payment_id,
                    "razorpay_signature": "0" * 64,
                },
            )
            self.assertIn(b"Payment could not be verified", forged.data)
            with closing(sqlite3.connect(self.database_path)) as db:
                self.assertEqual(db.execute("SELECT payment_status FROM orders").fetchone()[0], "created")

            payment_payload = {
                "order_id": "order_test123",
                "amount": amount * 100,
                "currency": "INR",
                "status": "authorized",
            }
            with patch.object(website, "razorpay_request", return_value=payment_payload):
                authorized = self.post_form(
                    "/checkout/verify",
                    {
                        "order_number": order_number,
                        "razorpay_order_id": "order_test123",
                        "razorpay_payment_id": payment_id,
                        "razorpay_signature": signature,
                    },
                )
            self.assertIn(b"has not been captured", authorized.data)
            with closing(sqlite3.connect(self.database_path)) as db:
                self.assertEqual(db.execute("SELECT status FROM orders").fetchone()[0], "Awaiting payment")
            pending_order = self.client.get(f"/orders/{order_number}")
            self.assertIn(b"PAYMENT NOT CONFIRMED", pending_order.data)
            self.assertNotIn(b"PAYMENT VERIFIED", pending_order.data)
            with patch.dict(os.environ, gateway_credentials):
                resumed = self.post_form(f"/orders/{order_number}/pay", {})
            self.assertIn(b"Pay securely with Razorpay", resumed.data)

            payment_payload["status"] = "captured"
            with patch.object(website, "razorpay_request", return_value=payment_payload):
                confirmed = self.post_form(
                    "/checkout/verify",
                    {
                        "order_number": order_number,
                        "razorpay_order_id": "order_test123",
                        "razorpay_payment_id": payment_id,
                        "razorpay_signature": signature,
                    },
                )
            self.assertIn(b"PAYMENT VERIFIED", confirmed.data)
            with closing(sqlite3.connect(self.database_path)) as db:
                self.assertEqual(
                    db.execute("SELECT payment_status,status FROM orders").fetchone(),
                    ("captured", "Confirmed"),
                )
                self.assertEqual(db.execute("SELECT COUNT(*) FROM order_items").fetchone()[0], 1)
                self.assertEqual(
                    db.execute(
                        """SELECT provider,provider_order_id,provider_payment_id,status,
                                  signature_verified FROM payments"""
                    ).fetchone(),
                    ("razorpay", "order_test123", payment_id, "captured", 1),
                )

    def test_signed_payment_webhook_confirms_matching_captured_payment(self):
        gateway_config = {
            "RAZORPAY_KEY_ID": "rzp_test_public",
            "RAZORPAY_KEY_SECRET": "rzp_test_private",
            "RAZORPAY_WEBHOOK_SECRET": "webhook-secret",
            "STORE_LIVE": "1",
        }
        with patch.dict(os.environ, gateway_config):
            self.post_form("/cart/add/pulse-autoclave", {"quantity": "1"})
            self.register_customer()
            with patch.object(website, "create_razorpay_order", return_value="order_hook123"):
                self.post_form("/checkout/create-payment", self.checkout_values())
            with closing(sqlite3.connect(self.database_path)) as db:
                order_number, amount = db.execute(
                    "SELECT order_number,total_amount FROM orders"
                ).fetchone()
            event = {
                "event": "payment.captured",
                "payload": {
                    "payment": {
                        "entity": {
                            "id": "pay_hook123456",
                            "order_id": "order_hook123",
                            "amount": amount * 100,
                            "currency": "INR",
                            "status": "captured",
                        }
                    }
                },
            }
            body = json.dumps(event).encode()
            signature = hmac.new(b"webhook-secret", body, hashlib.sha256).hexdigest()
            invalid = self.client.post(
                "/payments/razorpay/webhook",
                data=body,
                headers={"Content-Type": "application/json", "X-Razorpay-Signature": "invalid"},
            )
            self.assertEqual(invalid.status_code, 400)
            captured = self.client.post(
                "/payments/razorpay/webhook",
                data=body,
                headers={"Content-Type": "application/json", "X-Razorpay-Signature": signature},
            )
            self.assertEqual(captured.status_code, 200)
            with closing(sqlite3.connect(self.database_path)) as db:
                self.assertEqual(
                    db.execute("SELECT payment_status,status FROM orders WHERE order_number=?", (order_number,)).fetchone(),
                    ("captured", "Confirmed"),
                )
                self.assertEqual(
                    db.execute(
                        """SELECT provider_payment_id,status,signature_verified FROM payments
                           WHERE provider_order_id='order_hook123'"""
                    ).fetchone(),
                    ("pay_hook123456", "captured", 1),
                )

    def test_legacy_orders_are_preserved_by_additive_migration(self):
        with closing(sqlite3.connect(self.database_path)) as db:
            db.execute(
                """CREATE TABLE orders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL, email TEXT NOT NULL, phone TEXT NOT NULL,
                    address TEXT NOT NULL, product TEXT NOT NULL, quantity INTEGER NOT NULL,
                    unit_price INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'Received',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )"""
            )
            db.execute(
                """INSERT INTO orders (name,email,phone,address,product,quantity,unit_price)
                   VALUES ('Legacy Buyer','legacy@example.com','9999999999','Pune','Sample device',2,1000)"""
            )
            db.commit()
        self.client.get("/")
        with closing(sqlite3.connect(self.database_path)) as db:
            legacy = db.execute(
                "SELECT name,product,quantity,unit_price,payment_status,order_number FROM orders WHERE id=1"
            ).fetchone()
        self.assertEqual(legacy[:5], ("Legacy Buyer", "Sample device", 2, 1000, "not_applicable"))
        self.assertTrue(legacy[5].startswith("NM-"))

    def test_checkout_totals_apply_coupon_shipping_and_tax_server_side(self):
        with patch.dict(
            os.environ,
            {
                "SHIPPING_FLAT_RATE": "250",
                "FREE_SHIPPING_THRESHOLD": "5000",
                "TAX_RATE_PERCENT": "10",
            },
        ):
            self.client.get("/")
            with closing(sqlite3.connect(self.database_path)) as db:
                db.execute(
                    """INSERT INTO coupons
                       (code,discount_type,discount_value,minimum_subtotal,max_uses)
                       VALUES ('SAVE10','percent',10,1000,1)"""
                )
                db.commit()
            with website.app.app_context():
                totals = website.calculate_order_totals(2000, "SAVE10")
                self.assertEqual(
                    {key: totals[key] for key in ("subtotal", "discount", "shipping", "tax", "total")},
                    {"subtotal": 2000, "discount": 200, "shipping": 250, "tax": 205, "total": 2255},
                )
                self.assertEqual(website.calculate_order_totals(6000)["shipping"], 0)

    def test_admin_manages_coupon_and_cart_applies_it(self):
        self.client.get("/")
        with self.client.session_transaction() as browser_session:
            browser_session.clear()
            browser_session["csrf_token"] = "test-csrf-token"
        self.post_form("/admin", {"password": "test-admin-password"})
        created = self.post_form(
            "/admin/coupons",
            {
                "code": "SAVE10",
                "discount_type": "percent",
                "discount_value": "10",
                "minimum_subtotal": "1000",
                "max_uses": "1",
                "is_active": "1",
            },
        )
        self.assertIn(b"Coupon saved", created.data)
        self.post_form("/cart/add/pulse-autoclave", {"quantity": "1"})
        applied = self.post_form("/cart/coupon", {"code": "SAVE10"})
        self.assertIn(b"Coupon applied", applied.data)
        self.assertIn(b"SAVE10", applied.data)
        with closing(sqlite3.connect(self.database_path)) as db:
            db.execute("UPDATE coupons SET uses_count=1 WHERE code='SAVE10'")
            db.commit()
        exhausted = self.post_form("/cart/coupon", {"code": "SAVE10"})
        self.assertIn(b"fully redeemed", exhausted.data)

    def test_invalid_csrf_and_invalid_form_do_not_persist(self):
        response = self.client.post("/request-quote", data={"name": "Asha"})
        self.assertEqual(response.status_code, 400)
        invalid = self.post_form(
            "/request-quote",
            {"name": "Asha", "email": "bad", "phone": "", "product": "Aura Dental Chair", "quantity": "1"},
        )
        self.assertEqual(invalid.status_code, 200)
        self.assertIn(b"Enter a valid name, email address, and phone number", invalid.data)
        with closing(sqlite3.connect(self.database_path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM quotes").fetchone()[0], 0)

    def test_multi_product_quote_cart_and_customer_fields_are_persisted(self):
        first = self.post_form("/quote-cart/add/aura-dental-chair", {"quantity": "2"})
        second = self.post_form("/quote-cart/add/orion-intraoral-scanner", {"quantity": "1"})
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        cart = self.client.get("/quote-cart")
        self.assertIn(b"Aura Dental Chair", cart.data)
        self.assertIn(b"Orion Intraoral Scanner", cart.data)

        submitted = self.post_form(
            "/request-quote",
            {
                "name": "Asha Rao",
                "email": "asha@example.com",
                "phone": "+91 99999 99999",
                "organisation": "Asha Dental Clinic",
                "city": "Pune",
                "state": "Maharashtra",
                "preferred_contact": "WhatsApp",
                "message": "Planning equipment for two operatories.",
                "item_slug": ["aura-dental-chair", "orion-intraoral-scanner"],
                "item_model": ["AC-100", "OS-200"],
                "item_quantity": ["2", "1"],
            },
        )
        self.assertEqual(submitted.status_code, 200)
        self.assertIn(b"Enquiry received", submitted.data)
        enquiry_id = re.search(rb"NQ-\d{8}-[A-Z0-9_-]{16}", submitted.data).group().decode()
        with closing(sqlite3.connect(self.database_path)) as db:
            quote = db.execute(
                """SELECT enquiry_id,name,email,phone,organisation,city,state,preferred_contact,status
                   FROM quotes"""
            ).fetchone()
            self.assertEqual(
                quote,
                (
                    enquiry_id, "Asha Rao", "asha@example.com", "+91 99999 99999",
                    "Asha Dental Clinic", "Pune", "Maharashtra", "WhatsApp", "New",
                ),
            )
            items = db.execute(
                "SELECT product_name,model_number,quantity FROM quote_items ORDER BY position"
            ).fetchall()
            self.assertEqual(
                items,
                [
                    ("Aura Dental Chair", "AC-100", 2),
                    ("Orion Intraoral Scanner", "OS-200", 1),
                ],
            )
            self.assertEqual(
                db.execute("SELECT event_type,to_status FROM quote_history").fetchall(),
                [("Submitted", "New")],
            )
        with self.client.session_transaction() as browser_session:
            self.assertNotIn("quote_cart", browser_session)

    def test_admin_quote_search_status_notes_history_and_csv(self):
        self.post_form(
            "/request-quote",
            {
                "name": "=Asha Rao",
                "email": "asha@example.com",
                "phone": "9999999999",
                "organisation": "Asha Dental Clinic",
                "city": "Pune",
                "state": "Maharashtra",
                "preferred_contact": "Email",
                "product_slug": "orion-intraoral-scanner",
                "quantity": "2",
                "model": "OS-200",
            },
        )
        with closing(sqlite3.connect(self.database_path)) as db:
            quote_id = db.execute("SELECT id FROM quotes").fetchone()[0]

        with self.client.session_transaction() as browser_session:
            browser_session.clear()
            browser_session["csrf_token"] = "test-csrf-token"
        self.assertEqual(self.client.get("/admin/quotes").status_code, 302)
        login = self.post_form("/admin", {"password": "test-admin-password"})
        self.assertIn(b"Requests,", login.data)

        listing = self.client.get("/admin/quotes?q=asha&status=New")
        self.assertEqual(listing.status_code, 200)
        self.assertIn(b"Asha Dental Clinic", listing.data)
        self.assertIn(b"OS-200", listing.data)

        detail = self.post_form(
            f"/admin/quotes/{quote_id}",
            {"action": "status", "status": "Quotation Sent"},
        )
        self.assertIn(b"Quotation Sent", detail.data)
        noted = self.post_form(
            f"/admin/quotes/{quote_id}",
            {"action": "note", "note": "Sent quote by email; follow up next week."},
        )
        self.assertIn(b"Internal note saved", noted.data)
        with closing(sqlite3.connect(self.database_path)) as db:
            self.assertEqual(
                db.execute("SELECT status FROM quotes WHERE id = ?", (quote_id,)).fetchone()[0],
                "Quotation Sent",
            )
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM quote_notes WHERE quote_id = ?", (quote_id,)).fetchone()[0],
                1,
            )
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM quote_history WHERE quote_id = ?", (quote_id,)).fetchone()[0],
                3,
            )
        export = self.client.get("/admin/quotes/export.csv?q=asha&status=Quotation%20Sent")
        self.assertEqual(export.status_code, 200)
        self.assertIn(b"text/csv", export.content_type.encode())
        self.assertIn(b"OS-200", export.data)
        self.assertIn(b"'=Asha Rao", export.data)

    def test_unlisted_equipment_is_saved_and_unquotable_products_are_rejected(self):
        invalid = self.post_form(
            "/request-quote",
            {
                "name": "Asha Rao",
                "email": "asha@example.com",
                "phone": "9999999999",
                "preferred_contact": "Email",
                "product_slug": "pulse-autoclave",
                "quantity": "1",
                "message": "Please quote this item.",
            },
        )
        self.assertIn(b"Choose a valid product", invalid.data)

        submitted = self.post_form(
            "/request-quote",
            {
                "name": "Asha Rao",
                "email": "asha@example.com",
                "phone": "9999999999",
                "preferred_contact": "Phone",
                "other_product": "Portable diagnostic unit",
                "model": "DX-4",
                "quantity": "3",
                "message": "Please advise on the sample requirement.",
            },
        )
        self.assertIn(b"Enquiry received", submitted.data)
        with closing(sqlite3.connect(self.database_path)) as db:
            self.assertEqual(
                db.execute(
                    "SELECT product_name,model_number,quantity,product_id FROM quote_items"
                ).fetchone(),
                ("Portable diagnostic unit", "DX-4", 3, None),
            )

    def test_existing_quote_schema_migrates_without_losing_records(self):
        with closing(sqlite3.connect(self.database_path)) as db:
            db.execute(
                """CREATE TABLE quotes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL, email TEXT NOT NULL, phone TEXT NOT NULL,
                    organisation TEXT, product TEXT NOT NULL, quantity INTEGER NOT NULL,
                    message TEXT, status TEXT NOT NULL DEFAULT 'New',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )"""
            )
            db.execute(
                """INSERT INTO quotes (name,email,phone,organisation,product,quantity,status)
                   VALUES ('Legacy Contact','legacy@example.com','9999999999','Old Clinic','Scanner',1,'Quoted')"""
            )
            db.commit()
        self.assertEqual(self.client.get("/").status_code, 200)
        with closing(sqlite3.connect(self.database_path)) as db:
            migrated = db.execute(
                "SELECT enquiry_id,status,city,state,preferred_contact FROM quotes WHERE id = 1"
            ).fetchone()
            self.assertRegex(migrated[0], r"NQ-\d{8}-[A-Z0-9_-]{16}")
            self.assertEqual(migrated[1:], ("Quotation Sent", "", "", "Email"))
            self.assertEqual(
                db.execute("SELECT event_type FROM quote_history WHERE quote_id = 1").fetchone()[0],
                "Imported",
            )

    def test_configured_smtp_sends_customer_and_admin_notifications(self):
        with patch.dict(
            os.environ,
            {
                "SMTP_HOST": "smtp.example.test",
                "SMTP_FROM": "quotes@example.test",
                "ADMIN_NOTIFICATION_EMAIL": "sales@example.test",
            },
        ), patch("app.smtplib.SMTP") as smtp_factory:
            smtp = smtp_factory.return_value.__enter__.return_value
            response = self.post_form(
                "/request-quote",
                {
                    "name": "Asha Rao",
                    "email": "asha@example.com",
                    "phone": "9999999999",
                    "preferred_contact": "Email",
                    "message": "Please advise on a new clinic setup.",
                },
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(smtp.send_message.call_count, 2)


if __name__ == "__main__":
    unittest.main()
