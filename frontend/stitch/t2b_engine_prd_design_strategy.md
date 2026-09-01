# T2B Engine Design System & PRD

## Overview
T2B ("Tap-to-Buy") Engine is an AI-powered lead-generation and sales-automation platform for home-service businesses (roofing, HVAC, solar).

## Brand Identity
- **Personality:** Premium, Sharp, Confident, Fast (Stripe/Linear/Vercel vibe).
- **Core Palette:** 
  - Base: Deep Slate/Navy (#0B1F2A)
  - Accent: Electric Teal (#14B8A6)
  - Motif: Warm Amber (#F59E0B) for home/lead visual elements.
- **Typography:** 
  - Display: Space Grotesk (Bold)
  - Body: Inter (Regular/Medium)
- **Motifs:** Roof-line geometry (SVG angles), WhatsApp green (#25D366) only for channel-specific UI.

## Screen List
1. **Landing Page (/)**: Hero with WhatsApp focus, 3-step how it works, pricing preview, FAQ.
2. **Pricing (/pricing)**: Pay-per-lead vs Subscription toggle, comparison table.
3. **How it Works (/how-it-works)**: Deep dive into sourcing -> enrichment -> AI sales agent.
4. **Dashboard (/app)**: Dark mode lead management workspace.
5. **Auth (/login, /signup)**: Minimal light/dark shells.
6. **Contact (/contact)**: Inquiry form + messaging CTAs.

## Design References
1. **Linear**: For utility-chic aesthetic and command-menu feel.
2. **Vercel**: For typography and high-contrast dark mode.
3. **Stripe**: For sophisticated gradients and layout structure.

## Technical Decision
- **Toolchain**: Vanilla HTML/CSS (Custom Properties) + JS. No build step.
- **API**: Configurable base URL with a `mock=1` client.
- **Icons**: Inline SVG.
