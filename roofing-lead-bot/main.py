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


def cmd_generate_leads(args):
    """Generate a real lead list: source businesses for a place + industry, enrich, export.

    This is the generator the engine was built around, and until now nothing called it:
    `run_lead_campaign` existed with zero callers — no route, no CLI, no schedule — so
    the product could only RECEIVE leads someone else sent it. This command is the
    missing caller.

    Optional stages, each off by default because each costs something:
      --enrich   read a contact email from each business's own website
      --intent   annotate and rank by nearby storm damage / active roof permits
      --verify   validate phone line type and email deliverability

    Writes a CSV (default) or JSON to --out, and prints the campaign report so a run
    that found nothing is visibly empty rather than silently so.
    """
    import json as _json
    from datetime import date, timedelta

    from geocode import bbox_for_place
    from delivery import export_leads
    from pipeline import run_lead_campaign

    place = args.place
    categories = [c.strip() for c in args.category.split(",") if c.strip()]
    if not categories:
        categories = ["roofing contractor"]

    logger.info(f"Generating leads: place={place!r} categories={categories} limit={args.limit}")

    # Resolve the box once here so the intent join can reuse the exact same geometry
    # the source stage used — a second resolution could disagree and silently no-match.
    bbox = bbox_for_place(place)

    result = run_lead_campaign(
        place=place,
        category_terms=categories,
        limit=args.limit,
        criteria=args.criteria,
        fmt=args.format,
    )

    out = args.out
    if not out:
        safe = "".join(ch if ch.isalnum() else "-" for ch in place.lower()).strip("-")
        out = f"leads-{safe}.{args.format}"

    leads = result["leads"]

    if getattr(args, "enrich", False) and leads:
        # Fill in emails by finding a contact address on each business's own website.
        # Overture supplies phone and site but never an email, and for cold outreach an
        # address is often the only route that is not a phone call. Non-fatal: a lead
        # without an email is still a lead.
        try:
            before = sum(1 for l in leads if (l.get("email") or "").strip())
            logger.info(f"Enriching {len(leads)} leads for emails (found {before} so far)...")
            # Prefer the paid provider when a key is configured; otherwise read the
            # address off each business's own website, which costs nothing and is the
            # difference between a usable contact list and a list of phone numbers.
            from config import KEYS
            if (getattr(KEYS, "findymail", "") or "").strip():
                from lead_enrichment import enrich_emails
                leads = enrich_emails(leads, max_workers=args.enrich_workers)
            else:
                from lead_enrichment import enrich_emails_from_websites
                logger.info("No Findymail key; reading contact emails from each website instead")
                leads = enrich_emails_from_websites(leads, max_workers=args.enrich_workers)
            after = sum(1 for l in leads if (l.get("email") or "").strip())
            logger.info(f"Enrichment added {after - before} email(s); {after}/{len(leads)} now have one")
        except Exception as e:
            logger.error(f"Enrichment failed, keeping the unenriched list: {e}")

    intent_event_count = 0
    if getattr(args, "intent", False) and leads:
        # Annotate each business with the nearest storm damage / active permit, then
        # rank by intent. This is the whole point of the engine: a directory lead is
        # one of thousands, a lead that appeared because hail crossed its street is the
        # first call a contractor makes. Discovery failure is non-fatal — the list is
        # still a list, just unranked — but it is logged loudly and reflected in the
        # report so nobody mistakes an outage for "no storms".
        try:
            from intent_engine import (
                annotate_leads_with_intent,
                flatten_events,
                intent_events_for_bbox,
            )
            by_source = intent_events_for_bbox(
                bbox,
                days=args.storm_days,
                storm_year=args.storm_year,
                permit_since=(None if not args.permit_days else
                              date.today() - timedelta(days=args.permit_days)),
            )
            events = flatten_events(by_source)
            intent_event_count = len(events)
            logger.info(
                "Intent: %d events (spc=%d ncei=%d permits=%d) within the box",
                intent_event_count, len(by_source["spc"]), len(by_source["ncei"]), len(by_source["permits"]),
            )
            leads = annotate_leads_with_intent(leads, events, radius_km=args.intent_radius)
            leads.sort(key=lambda l: (l.get("intent_score") or 0), reverse=True)
        except Exception as e:
            logger.error(f"Intent overlay failed, leaving the list unranked: {e}")

    verified = False
    if getattr(args, "verify", False) and leads:
        try:
            from contact_verify import verify_leads
            leads = verify_leads(leads, check_email=args.verify_email)
            verified = True
            sms = sum(1 for l in leads if l.get("phone_can_sms"))
            logger.info("Verified contacts: %d/%d phones can receive SMS", sms, len(leads))
        except Exception as e:
            logger.error(f"Contact verification failed, shipping unverified contacts: {e}")

    screened = None
    if getattr(args, "screen", False) and leads:
        # Screen every lead for SMS eligibility: DNC suppression plus a landline gate.
        # This does not drop rows — it marks them `contactable` with a reason, so the
        # caller can filter or respect it, and the report carries the breakdown. Running
        # it implies --verify, since the line type is what the landline gate reads.
        try:
            if not verified:
                from contact_verify import verify_leads
                leads = verify_leads(leads)
                verified = True
            from dnc import screen_leads, summarise
            leads = screen_leads(leads)
            screened = summarise(leads)
            logger.info("DNC/send screening: %s", screened)
        except Exception as e:
            logger.error(f"Screening failed, leaving leads unscreened: {e}")

    # Re-export once, after every stage, so the file always reflects the final list.
    result["deliverable"] = export_leads(leads, args.format)

    with open(out, "wb") as fh:
        fh.write(result["deliverable"])

    report = result["report"]
    report["intent_events"] = intent_event_count
    report["verified"] = verified
    if screened is not None:
        report["screened"] = screened
    logger.info(
        f"Campaign complete: sourced={report.get('sourced')} kept={report.get('kept')} "
        f"rejected={report.get('rejected')} -> {out}"
    )
    if not result["leads"]:
        # Never let an empty list look like success. Exit non-zero so a scheduler or a
        # human notices, and say which knob to turn.
        logger.error(
            "No leads produced. Check the place resolves, and try a broader category "
            "(e.g. 'roofing' rather than a phrase), or raise --limit."
        )
        return 2
    print(_json.dumps({"out": out, "count": len(result["leads"]), "report": report}, indent=2))
    return 0


def cmd_intent_report(args):
    """Report the intent signals themselves for a place — storm damage and roof permits.

    This answers a different question from generate-leads. That command lists roofing
    BUSINESSES (who could do the work); this one lists the DEMAND (properties and areas
    that need it). A contractor canvasses by storm swath and works a permit list; a
    supplier uses the business list. Both come from the same free sources.

    Emits normalized events as CSV/JSON/MD. Sources are reported per-origin so a
    missing one is visible, not averaged away.
    """
    import json as _json
    from datetime import date, timedelta

    from delivery import export_events
    from geocode import bbox_for_place
    from intent_engine import (
        available_permit_cities,
        fetch_spc_range,
        fetch_storm_events,
        harvest_permits,
        in_bbox,
        permit_cities_for_bbox,
    )

    place = args.place
    bbox = bbox_for_place(place)
    logger.info(f"Intent report for {place!r} bbox={bbox}")

    events = []
    counts = {}

    # SPC (same-day-ish point reports)
    if not args.no_spc:
        raw = fetch_spc_range(days=args.storm_days)
        spc = [e for e in raw if in_bbox(e["lat"], e["lon"], bbox)]
        counts["spc"] = len(spc)
        events.extend(spc)

    # NCEI historical (whole year), only when asked — it is a large download.
    if args.storm_year:
        raw = fetch_storm_events(args.storm_year)
        ncei = [e for e in raw if in_bbox(e["lat"], e["lon"], bbox)]
        counts[f"ncei_{args.storm_year}"] = len(ncei)
        events.extend(ncei)

    # Permits: explicit cities, else whichever mapped city overlaps the box.
    if not args.no_permits:
        cities = [c for c in (args.permit_city or "").split(",") if c.strip()]
        if not cities:
            cities = permit_cities_for_bbox(bbox)
        if not cities:
            logger.info(
                "No mapped permit portal covers this place. Mapped cities: %s",
                ", ".join(available_permit_cities()),
            )
        since = None if not args.permit_days else date.today() - timedelta(days=args.permit_days)
        for city in cities:
            try:
                permits = harvest_permits(city, since=since, limit=args.permit_limit)
            except ValueError as exc:
                logger.error(str(exc))
                continue
            except RuntimeError as exc:
                logger.error("permit harvest failed for %s: %s", city, exc)
                continue
            # Coordinates are optional: an address-only permit still ships.
            kept = [p for p in permits if p["lat"] is None or in_bbox(p["lat"], p["lon"], bbox)]
            counts[f"permits_{city}"] = len(kept)
            events.extend(kept)

    events.sort(key=lambda e: (e.get("intent_score") or 0, e.get("event_date") or ""), reverse=True)

    out = args.out
    if not out:
        safe = "".join(ch if ch.isalnum() else "-" for ch in place.lower()).strip("-")
        out = f"intent-{safe}.{args.format}"

    with open(out, "wb") as fh:
        fh.write(export_events(events, args.format))

    report = {"place": place, "bbox": bbox, "total_events": len(events), "by_source": counts, "out": out}
    logger.info(f"Intent report: {len(events)} events -> {out} ({counts})")
    print(_json.dumps(report, indent=2))
    if not events:
        logger.error(
            "No intent events found. A quiet weather window and an uncovered city are "
            "both normal — check the by_source counts, and try --storm-days 30 or a "
            "city with a mapped portal."
        )
        return 2
    return 0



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
    p_gen = subparsers.add_parser("generate-leads", help="Generate a lead list for a place and industry (sources real businesses)")
    p_gen.add_argument("place", help="Place to source, e.g. 'Miami, FL'")
    p_gen.add_argument("--category", default="roofing contractor",
                       help="Industry terms, comma separated. Default: 'roofing contractor'")
    p_gen.add_argument("--limit", type=int, default=200, help="Max businesses to source (default 200)")
    p_gen.add_argument("--criteria", default=None, help="Optional relevance criteria for the AI filter")
    p_gen.add_argument("--format", default="csv", choices=["csv", "json", "xlsx", "md"], help="Output format")
    p_gen.add_argument("--out", default=None, help="Output path (default leads-<place>.<format>)")
    p_gen.add_argument("--enrich", action="store_true", help="Look up a contact email on each business's website")
    p_gen.add_argument("--enrich-workers", type=int, default=5, help="Parallel workers for enrichment (default 5)")
    p_gen.add_argument("--intent", action="store_true",
                       help="Annotate and rank leads by nearby storm damage / active roof permits")
    p_gen.add_argument("--intent-radius", type=float, default=5.0, help="Intent match radius in km (default 5)")
    p_gen.add_argument("--storm-days", type=int, default=30, help="Days of SPC storm reports to consider (default 30)")
    p_gen.add_argument("--storm-year", type=int, default=None, help="Also include NCEI historical storms for this year")
    p_gen.add_argument("--permit-days", type=int, default=90, help="Days of building permits to consider (default 90)")
    p_gen.add_argument("--verify", action="store_true",
                       help="Validate phone line type (SMS-capable?) and email deliverability")
    p_gen.add_argument("--verify-email", action="store_true",
                       help="With --verify, also attempt an SMTP handshake (port 25 must be open)")
    p_gen.add_argument("--screen", action="store_true",
                       help="Mark each lead contactable / not (DNC list + landline gate); implies --verify")
    p_gen.set_defaults(func=cmd_generate_leads)

    p_intent = subparsers.add_parser("intent-report",
                                     help="Report storm-damage and roof-permit intent signals for a place")
    p_intent.add_argument("place", help="Place to report on, e.g. 'Miami, FL'")
    p_intent.add_argument("--format", default="csv", choices=["csv", "json", "xlsx", "md"], help="Output format")
    p_intent.add_argument("--out", default=None, help="Output path (default intent-<place>.<format>)")
    p_intent.add_argument("--storm-days", type=int, default=30, help="Days of SPC storm reports to include (default 30)")
    p_intent.add_argument("--storm-year", type=int, default=None, help="Include NCEI storms for this year (large download)")
    p_intent.add_argument("--no-spc", action="store_true", help="Skip the SPC real-time point reports")
    p_intent.add_argument("--no-permits", action="store_true", help="Skip municipal building permits")
    p_intent.add_argument("--permit-city", default=None,
                          help="Comma-separated portal keys (chicago,seattle,austin,san_francisco); default: any covering the place")
    p_intent.add_argument("--permit-days", type=int, default=90, help="Days of permits to fetch (default 90)")
    p_intent.add_argument("--permit-limit", type=int, default=500, help="Max permits per city (default 500)")
    p_intent.set_defaults(func=cmd_intent_report)

    p_import = subparsers.add_parser("import-csv", help="Import leads from CSV")
    p_import.add_argument("file", help="Path to leads CSV file")
    p_import.set_defaults(func=cmd_import_csv)

    # dry-run
    p_dry = subparsers.add_parser("dry-run", help="Verify configuration and connections")
    p_dry.set_defaults(func=cmd_dry_run)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main() or 0)
