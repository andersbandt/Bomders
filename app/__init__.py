from __future__ import annotations

from flask import Flask

from app.db import db, migrate


def create_app(config_object: str | None = None) -> Flask:
    app = Flask(__name__)
    app.config.from_object(config_object or "app.config.DevConfig")

    db.init_app(app)
    migrate.init_app(app, db)

    from app.routes import projects, inventory, orders, digikey, carts
    app.register_blueprint(projects.bp)
    app.register_blueprint(inventory.bp)
    app.register_blueprint(orders.bp)
    app.register_blueprint(digikey.bp)
    app.register_blueprint(carts.bp)

    # Phase-1 convenience: create tables on first start so the dev DB exists without Alembic.
    # Phase 3 replaces this with `flask db upgrade` once the schema stabilizes.
    from app import models  # noqa: F401 — ensure models are imported before create_all
    if not app.config.get("TESTING"):
        with app.app_context():
            db.create_all()
            # Add columns introduced after initial create_all (SQLite doesn't support IF NOT EXISTS)
            for stmt in [
                "ALTER TABLE parts ADD COLUMN dk_pn_ct VARCHAR(128)",
                "ALTER TABLE parts ADD COLUMN preferred_dk_pn VARCHAR(128)",
                "ALTER TABLE inventory_ledger ADD COLUMN unit_price REAL",
                "ALTER TABLE cart_lines ADD COLUMN pricing_tiers_json TEXT",
            ]:
                try:
                    db.session.execute(db.text(stmt))
                    db.session.commit()
                except Exception:
                    db.session.rollback()

    app.jinja_env.globals["zip"] = zip

    @app.get("/")
    def _index():
        from flask import redirect, url_for
        return redirect(url_for("projects.list_projects"))

    return app
