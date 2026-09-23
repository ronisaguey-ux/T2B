"""CONV-02 regression: the consumer lead form must actually POST and tell the truth.

`frontend/assets/js/consumer.js` used to show the success panel unconditionally
and make zero network requests — a consumer was told a roofer had been contacted
while no lead existed. This suite drives the real `submitForm()` through a
minimal DOM + a mocked `fetch`, and asserts on two things that matter:

  1. the REQUEST — one POST to `/api/leads/intake` carrying the full field set;
  2. the PANEL — 201 -> success, 409 -> already, 400/429 -> error (and the 400
     points at the offending field), and success is NEVER shown without a 201.

It fails against the original consumer.js (which made no request and always
showed success) and passes against the rewritten one. The dynamic check runs in
node because there is no jsdom in this repo and the file is browser JavaScript.
"""

import json
import os
import pathlib
import shutil
import subprocess
import tempfile

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
CONSUMER_JS = REPO_ROOT / "frontend" / "assets" / "js" / "consumer.js"

# Minimal DOM + fetch harness. `document` exposes the ids the form touches and a
# `.form-step` collection; `fetch` is swapped per scenario to return a canned
# HTTP status. The file is loaded with an indirect eval (it is a plain script —
# no import/export — despite being served as type="module").
NODE_HARNESS = r"""
const fs = require('fs');
const path = process.argv[2];
if (!path) { process.stderr.write('usage: node harness.js <consumer.js>\n'); process.exit(2); }

function makeEl(id, opts = {}) {
  const self = {
    id,
    value: opts.value || '',
    checked: !!opts.checked,
    innerText: opts.innerText || '',
    textContent: opts.textContent || '',
    disabled: false,
    style: {},
    dataset: opts.dataset || {},
    hidden: !!opts.hidden,
    focused: false,
    classes: new Set(opts.hidden ? ['hidden'] : []),
    classList: {
      add(c) { self.classes.add(c); if (c === 'hidden') self.hidden = true; },
      remove(c) { self.classes.delete(c); if (c === 'hidden') self.hidden = false; },
      toggle(c, f) {
        const on = f === undefined ? !self.classes.has(c) : !!f;
        if (on) this.add(c); else this.remove(c);
      },
    },
    focus() { self.focused = true; },
  };
  return self;
}

const PANEL_IDS = ['success-state', 'already-state', 'error-state'];
const ids = ['full-name','phone','zip','roof-size','roof-age','consent-checkbox','consent-copy',
  'error-message','submit-button','success-timing','progress-bar','progress-fill'].concat(PANEL_IDS);
const els = {};
for (const id of ids) els[id] = makeEl(id, { hidden: PANEL_IDS.includes(id) });

const steps = [
  makeEl('step1', { dataset: { step: '1' } }),
  makeEl('step2', { dataset: { step: '2' } }),
  makeEl('step3', { dataset: { step: '3' } }),
  els['success-state'],
  els['already-state'],
  els['error-state'],
];
steps[0].hidden = false;

const document = {
  getElementById: (id) => els[id] || null,
  querySelectorAll: (sel) => (sel === '.form-step' ? steps : []),
};

globalThis.window = globalThis;
globalThis.document = document;

(0, eval)(fs.readFileSync(path, 'utf8'));

function resetPanels() { for (const id of PANEL_IDS) els[id].hidden = true; }
function fillForm() {
  els['full-name'].value = 'Jordan Repro';
  els['phone'].value = '+15125550188';
  els['zip'].value = '78701';
  els['roof-size'].value = '1,500 - 3,000 sq ft';
  els['roof-age'].value = '10-20 years';
  els['consent-checkbox'].checked = true;
  els['consent-copy'].innerText = 'By checking this box, I consent to receive automated text messages.';
  els['submit-button'].textContent = 'Dispatch Request';
  els['submit-button'].disabled = false;
}

async function run(status, body) {
  let captured = null;
  globalThis.fetch = async (url, opts) => {
    captured = { url, method: opts.method, body: JSON.parse(opts.body) };
    return { status, ok: status >= 200 && status < 300, json: async () => body };
  };
  resetPanels();
  if (typeof window.selectIssue === 'function') window.selectIssue('Active leak');
  fillForm();
  await window.submitForm();
  return {
    requestMade: captured !== null,
    url: captured ? captured.url : null,
    body: captured ? captured.body : null,
    panel: PANEL_IDS.find((id) => !els[id].hidden) || null,
    errorMessage: els['error-message'].textContent,
  };
}

async function runRetry() {
  globalThis.fetch = async () => ({ status: 400, ok: false,
    json: async () => ({ error: 'Phone number is required', missing_element: 'phone' }) });
  resetPanels();
  if (typeof window.selectIssue === 'function') window.selectIssue('Active leak');
  fillForm();
  await window.submitForm();
  els['phone'].focused = false;
  if (typeof window.retryForm === 'function') window.retryForm();
  return { phoneFocused: els['phone'].focused === true, step3Visible: !steps[2].hidden };
}

(async () => {
  const out = {
    selectIssueDefined: typeof window.selectIssue === 'function',
    retryFormDefined: typeof window.retryForm === 'function',
    scenarios: {
      '201': await run(201, { status: 'created', lead_id: 'lead_1' }),
      '409': await run(409, { error: 'A request for this phone number was already received', status: 'already_received' }),
      '400': await run(400, { error: 'Phone number is required', missing_element: 'phone' }),
      '429': await run(429, { error: 'Too many requests. Please try again later.' }),
    },
    retry: await runRetry(),
  };
  process.stdout.write(JSON.stringify(out));
  process.exit(0);
})().catch((e) => { process.stderr.write(String(e && e.stack || e)); process.exit(2); });
"""


def _run_harness(consumer_path: pathlib.Path) -> dict:
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not available on PATH — cannot drive the JS")

    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(NODE_HARNESS)
        harness_path = f.name
    try:
        proc = subprocess.run(
            [node, harness_path, str(consumer_path)],
            capture_output=True, text=True, timeout=60,
        )
    finally:
        os.unlink(harness_path)

    if proc.returncode != 0:
        raise AssertionError(
            f"harness exited {proc.returncode}\nstdout={proc.stdout}\nstderr={proc.stderr}"
        )
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        raise AssertionError(f"harness emitted non-JSON: {proc.stdout!r}")


def test_consumer_js_source_commits_to_the_intake_endpoint():
    """Static oracle (independent of the DOM harness): the file must reference the
    intake endpoint and an actual network call, not just rearrange panels."""
    src = CONSUMER_JS.read_text()
    assert "/api/leads/intake" in src, "consumer.js does not reference the intake endpoint"
    assert "fetch(" in src, "consumer.js contains no fetch call"


def test_submit_posts_the_full_lead_and_shows_success_only_on_201():
    out = _run_harness(CONSUMER_JS)
    assert out.get("error") is None, out

    s201 = out["scenarios"]["201"]
    assert s201["requestMade"], "submitForm made no request on a valid submission"
    assert s201["url"].endswith("/api/leads/intake"), s201["url"]
    body = s201["body"]
    for key in ("name", "phone", "zip", "issue", "roof_size", "roof_age", "consent", "copy"):
        assert key in body, f"request body missing {key!r}: {body}"
    assert body["consent"] is True, "consent must be sent as the boolean true"
    assert s201["panel"] == "success-state", f"201 did not show success: {s201['panel']}"


def test_each_outcome_selects_the_honest_panel():
    out = _run_harness(CONSUMER_JS)
    s = out["scenarios"]

    assert s["409"]["panel"] == "already-state", f"409 -> {s['409']['panel']}"
    assert s["400"]["panel"] == "error-state", f"400 -> {s['400']['panel']}"
    assert s["429"]["panel"] == "error-state", f"429 -> {s['429']['panel']}"

    # Success is reachable ONLY on a 201 — the core of CONV-02.
    for key in ("409", "400", "429"):
        assert s[key]["panel"] != "success-state", f"{key} must never show success"


def test_400_points_at_the_offending_field_and_retry_returns_to_the_form():
    out = _run_harness(CONSUMER_JS)
    assert out.get("retryFormDefined"), "retryForm is not defined"

    s400 = out["scenarios"]["400"]
    assert "Phone number is required" in (s400.get("errorMessage") or ""), s400

    retry = out["retry"]
    assert retry["step3Visible"], "retryForm did not return to a usable form"
    assert retry["phoneFocused"], "retryForm did not point at the offending field"
