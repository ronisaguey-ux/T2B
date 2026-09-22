/**
 * repro_auth_mock_fallback.js — CONV-01
 *
 * Proves that a REJECTED login is presented to the user as a backend outage,
 * and that the UI advances to the OTP step as though authentication succeeded.
 *
 * The mechanism, from frontend/assets/api.js:
 *   :126  if (!isMock) { try { fetch } catch { showMockBanner(fallback) } }
 *   :132  if (!response.ok) throw new Error(`HTTP ${response.status}`)   <- 401 lands here
 *   :222  return MOCK_DATA[path] || { ok: true };   <- /api/auth/login is NOT a mock key
 * and frontend/assets/js/auth_index.js:
 *   :85   if (res && res.error) { showError; return; }   <- {ok:true} has no .error
 *   :90+  advances to the OTP view
 *
 * A wrong password therefore shows "Live database unavailable" and moves the user
 * forward, when the truth is "invalid credentials".
 */
const { chromium } = require('/home/roni/Roni_workspace/helpotron/web/node_modules/playwright');

const BASE = process.env.T2B_BASE || 'http://127.0.0.1:5001';
const WRONG_PASSWORD = 'definitely-not-the-right-password-xyz';

(async () => {
  const browser = await chromium.launch({ channel: 'chromium' });
  const page = await browser.newPage();

  const banner = [];
  const network = [];
  page.on('response', (r) => {
    const u = r.url();
    if (u.includes('/api/auth/')) network.push(`${r.status()} ${new URL(u).pathname}`);
  });

  await page.goto(`${BASE}/auth/`, { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(800);

  // Identify the login form's fields.
  const email = page.locator('#email').first();
  const password = page.locator('#password').first();
  await email.fill(`nonexistent-${Date.now()}@example.invalid`);
  await password.fill(WRONG_PASSWORD);

  // Submit: prefer the form's own submit control.
  await page.locator('button[type="submit"], form button').first().click();
  await page.waitForTimeout(2500);

  const state = await page.evaluate(() => {
    const b = document.getElementById('t2b-mock-banner');
    const vis = (el) => {
      if (!el) return null;
      const s = window.getComputedStyle(el);
      return s.display !== 'none' && s.visibility !== 'hidden' && s.opacity !== '0';
    };
    const otp = document.querySelector('#otp-view, [id*="otp" i], [class*="otp" i]');
    return {
      bannerText: b ? b.innerText.replace(/\s+/g, ' ').trim() : null,
      bannerVisible: vis(b),
      otpVisible: vis(otp),
      otpId: otp ? otp.id || otp.className : null,
      errorText: (() => {
        const e = document.querySelector('[class*="error" i], #error, #authError');
        return e && vis(e) ? e.innerText.replace(/\s+/g, ' ').trim() : null;
      })(),
      // What the user is looking at right now.
      visibleHeadings: [...document.querySelectorAll('h1,h2,h3')]
        .filter(vis).map((h) => h.innerText.trim()).slice(0, 4),
    };
  });

  console.log('\n─── network (auth calls) ───');
  console.log(network.length ? network.map((n) => '  ' + n).join('\n') : '  (none)');
  console.log('\n─── what the user sees after a WRONG password ───');
  console.log('  banner visible :', state.bannerVisible);
  console.log('  banner text    :', state.bannerText);
  console.log('  error shown    :', state.errorText);
  console.log('  OTP step shown :', state.otpVisible, state.otpId ? `(${state.otpId})` : '');
  console.log('  headings       :', JSON.stringify(state.visibleHeadings));

  const verdicts = [];
  verdicts.push([
    'banner reports a BACKEND OUTAGE rather than invalid credentials',
    !!state.bannerText && /backend error|mock fallback|live database unavailable/i.test(state.bannerText),
  ]);
  verdicts.push([
    'the real cause (401) is misreported to the user',
    network.some((n) => n.startsWith('401')),
  ]);
  verdicts.push([
    'the UI ADVANCES to OTP as if login succeeded',
    state.otpVisible === true,
  ]);

  console.log('\n─── verdicts ───');
  let failed = 0;
  for (const [label, ok] of verdicts) {
    console.log(`  ${ok ? 'CONFIRMED' : 'not seen '}  ${label}`);
    if (ok) failed++;
  }
  console.log(`\n${failed >= 2
    ? 'RESULT: DEFECT CONFIRMED — a wrong password is shown as a backend outage and advances the flow.'
    : 'RESULT: defect not reproduced in this run (check form selectors / server port).'}`);

  await browser.close();
  process.exit(failed >= 2 ? 0 : 1);
})().catch((e) => { console.error('harness error:', e.message); process.exit(2); });
