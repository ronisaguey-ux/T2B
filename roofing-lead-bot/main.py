"""T2B Engine CLI entry point.

Commands:
    serve       Start production HTTP server using waitress
    migrate     Execute SQLite versioned database migrations
    seed        Seed database with test/demo data (contractors, leads)
    import-csv  Import lead records from a specified CSV file
    dry-run     Validate configuration and database connectivity without side effects
"""

import argparse
import sys
import os
import logging

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger("t2b.main")


def cmd_serve(args):
    """Start Waitress server with production concurrency tuning."""
    from waitress import serve
    from app import app
    from worker import start_worker
    from src.core.scheduler import start_scheduler
    start_worker()
    start_scheduler()
    port = getattr(args, "port", 5000) or 5000
    host = getattr(args, "host", "0.0.0.0") or "0.0.0.0"
    threads = getattr(args, "threads", 24) or 24
    logger.info(f"Starting T2B waitress server on {host}:{port} with {threads} threads...")
    serve(app, host=host, port=port, threads=threads, channel_timeout=120)


def cmd_migrate(args):
    """Run database migration runner."""
    from migrate_state import migrate
    logger.info("Executing database schema migrations...")
    migrate()
    logger.info("Database migration completed successfully.")


def cmd_seed(args):
    """Seed demo accounts, pricing tiers, and sample leads (development only)."""
    import sqlite3
    import json
    from config import settings
    from state_store import _get_conn
    from security.passwords import hash_password

    if settings.environment.lower() != "development":
        logger.warning("Seed skipped: demo credentials are development-only (ENVIRONMENT=%s)", settings.environment)
        return

    logger.info("Seeding demo contractor account and leads...")
    conn = _get_conn()
    with conn:
        # Create demo contractor
        pw_hash = hash_password("demo1234")
        conn.execute(
            """INSERT OR REPLACE INTO contractor_account 
               (contractor_id, email, password_hash, phone, business_name, credit_balance)
               VALUES (?, ?, ?, ?, ?, ?)""",
            ("demo_contractor_1", "demo@t2b.test", pw_hash, "+13055551234", "Apex Roofing Pros", 15)
        )
        # Create tenant
        conn.execute(
            """INSERT OR REPLACE INTO tenant (tenant_id, business_name, vertical, subscription_tier)
               VALUES (?, ?, ?, ?)""",
            ("demo_contractor_1", "Apex Roofing Pros", "roofing", "growth")
        )
        # Sample leads
        leads_data = [
            ("lead_101", "demo_contractor_1", "roofing", json.dumps({
                "company": "Biscayne Bay Commercial", "contact": "David Miller",
                "phone": "+19545551234", "email": "david@biscaynebay.com",
                "service": "Commercial TPO membrane replacement", "square_feet": 18000,
                "urgency": "High - active leak over server room", "score": 92
            }), 0.92, "qualified", "premium", 0),
            ("lead_102", "demo_contractor_1", "roofing", json.dumps({
                "company": "Sunset Heights HOA", "contact": "Sarah Jenkins",
                "phone": "+13055558765", "email": "hoa@sunsetheights.org",
                "service": "Tile roof inspection and repair", "units": 24,
                "urgency": "Medium - upcoming storm season", "score": 84
            }), 0.84, "qualified", "standard", 0),
            ("lead_103", "demo_contractor_1", "roofing", json.dumps({
                "company": "Pinecrest Residence", "contact": "Marcus Vance",
                "phone": "+17865554321", "email": "marcus.vance@gmail.com",
                "service": "Metal roof installation estimate", "budget": "$40k+",
                "urgency": "Ready to book consultation", "score": 96
            }), 0.96, "new", "premium", 1),
        ]
        for lid, tid, vert, ldata, score, status, tier, unlocked in leads_data:
            conn.execute(
                """INSERT OR REPLACE INTO lead 
                   (lead_id, tenant_id, vertical, lead_data, quality_score, status, price_tier, is_unlocked)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (lid, tid, vert, ldata, score, status, tier, unlocked)
            )
    logger.info("✅ Database seeded with demo contractor (demo@t2b.test / demo1234) and sample leads.")


def cmd_import_csv(args):
    """Import leads from CSV file."""
    import csv
    from state_store import _get_conn
    csv_file = args.file
    if not os.path.exists(csv_file):
        logger.error(f"File not found: {csv_file}")
        sys.exit(1)

    logger.info(f"Importing leads from {csv_file}...")
    conn = _get_conn()
    count = 0
    with open(csv_file, "r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        with conn:
            for row in reader:
                lid = f"csv_lead_{count+1}"
                conn.execute(
                    """INSERT OR REPLACE INTO lead 
                       (lead_id, tenant_id, vertical, lead_data, status)
                       VALUES (?, ?, ?, ?, ?)""",
                    (lid, "default", "roofing", str(row), "new")
                )
                count += 1
    logger.info(f"✅ Imported {count} leads from {csv_file}")


def cmd_dry_run(args):
    """Validate environment configuration and database connectivity without side effects."""
    logger.info("Performing pre-flight dry-run check...")
    from config import settings
    logger.info(f"Environment: {settings.environment}")
    logger.info(f"Allowed Origins: {settings.allowed_origins}")

    from state_store import _get_conn
    try:
        conn = _get_conn()
        conn.execute("SELECT 1")
        logger.info("✅ Database connection: OK")
    except Exception as e:
        logger.error(f"❌ Database connection failed: {e}")
        sys.exit(1)

    logger.info("✅ Dry run passed: All core services configured and accessible.")


def main():
    parser = argparse.ArgumentParser(description="T2B Engine Full-Stack Management CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    # serve
    p_serve = subparsers.add_parser("serve", help="Start HTTP waitress server")
    p_serve.add_argument("--host", default="0.0.0.0", help="Host address to bind")
    p_serve.add_argument("--port", type=int, default=5000, help="Port to listen on")
    p_serve.add_argument("--threads", type=int, default=24, help="Waitress worker threads")
    p_serve.set_defaults(func=cmd_serve)

    # migrate
    p_migrate = subparsers.add_parser("migrate", help="Run database migrations")
    p_migrate.set_defaults(func=cmd_migrate)

    # seed
    p_seed = subparsers.add_parser("seed", help="Seed database with demo data")
    p_seed.set_defaults(func=cmd_seed)

    # import-csv
    p_import = subparsers.add_parser("import-csv", help="Import leads from CSV")
    p_import.add_argument("file", help="Path to leads CSV file")
    p_import.set_defaults(func=cmd_import_csv)

    # dry-run
    p_dry = subparsers.add_parser("dry-run", help="Verify configuration and connections")
    p_dry.set_defaults(func=cmd_dry_run)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
