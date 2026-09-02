# Umami Self-Hosted Analytics Architecture & Deployment Guide

> **Note on Execution State**: Docker daemon socket is restricted (`permission denied`) in current environment. Local infrastructure containerization is deferred; the `/umami/*` same-origin proxy route is wired into `app.py` in accordance with the integration specification.

---

## 1. Overview
T2B Engine utilizes a self-hosted, PII-free Umami instance (v3.3) for anonymous client-side funnel tracking without reliance on third-party tracking scripts (Google Analytics, Mixpanel, etc.).

All telemetry stays strictly on-premises, preserving our Content Security Policy:
```http
Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; frame-ancestors 'none';
```

---

## 2. Same-Origin Proxy Configuration
To avoid external cross-origin connections, all client analytics pings route through the same-origin proxy:
- Endpoint: `/umami/*` -> `http://127.0.0.1:3000/*`
- Auth headers stripped at proxy boundary
- No client IPs or PII stored in Umami tables

---

## 3. Site IDs & Event Tracking Matrix

### Site A: Public Landing Pages (`site_id_a`)
Tracking 4 key visitor conversion milestones:
1. `cta_start_chat`: Visitor clicks "Start Live Chat"
2. `pricing_view`: Visitor views pricing cards (`#pricing`)
3. `contact_submit`: Inbound lead form submitted
4. `plan_select`: Contractor selects Starter / Growth / Pro plan

### Site B: Contractor Portal (`site_id_b`)
Tracking contractor dashboard engagement:
1. `portal_login`: Session authenticated
2. `lead_unlock_click`: Unlock lead button clicked
3. `dispute_click`: Lead dispute modal triggered
4. `filter_change`: Contractor changes vertical / location filter

---

## 4. Docker Compose Setup (When Daemon Available)
```yaml
version: '3.8'
services:
  umami:
    image: ghcr.io/umami-software/umami:postgresql-v3.3
    container_name: t2b-umami
    ports:
      - "127.0.0.1:3000:3000"
    environment:
      DATABASE_URL: postgresql://umami:secret@db:5432/umami
      DATABASE_TYPE: postgresql
      APP_SECRET: 32-character-random-secret-key
    restart: unless-stopped
```
