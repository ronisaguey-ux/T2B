# T2B Front End

Two parts:

- `stitch/` — the raw Google Stitch export (design source of truth):
  `t2b_engine_design_system/DESIGN.md` (token sheet + toolchain decision:
  vanilla HTML/CSS + JS, NO build step, `mock=1` API client) and
  `t2b_engine_prd_design_strategy.md` (brand, screens, references). Each
  screen has `code.html` + `screen.png` (desktop / mobile / animated).
- The production site is built from these designs by the audit prompt
  (AGENT_PROMPTS/02_audit_full_build_prompt.md) — static, configurable
  base URL (`window.T2B_API_BASE || "/api"`), sample-data mock mode.

NOTE (channel stack change, owner directive 09-01): the PRD still says
"WhatsApp focus". WhatsApp/Whapi is REMOVED from T2B. Channels are:
Twilio SMS + email verification, and Telegram Bot (BotFather) for mobile
texting. Rebrand any green `#25D366` usage to the Telegram/Twilio channel
hues, and rewrite channel copy accordingly.
