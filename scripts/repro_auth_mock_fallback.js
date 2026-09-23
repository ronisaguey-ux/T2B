/**
 * repro_auth_mock_fallback.js — CONV-01 (regression test)
 *
 * Asserts the FIXED behaviour for a wrong password:
 *   1. the user sees the real error ("Invalid email or password"), never
 *      "live database unavailable" / "BACKEND ERROR (MOCK FALLBACK)";
 *   2. the OTP step is NOT reached — the flow must not advance on a 401.
 *
 * Pre-fix, api.js fell back to mock data on any non-2xx and returned
 * `{ok:true}` for the unmapped /api/auth/login path, so auth_index.js read
 * `res.error === undefined` and advanced to the OTP view. This script exits 1
 * against that code and 0 against the fix.
 *
 * Requires: the app running on $T2B_BASE (default http://127.0.0.1:5001),
 * playwright available at the NODE_PATH below, and a headless chromium.
 */
const { chromium } = require('/home/roni/Roni_workspace/helpotron/web/node_modules/playwright');

const BASE = process.env.T2B_BASE || 'http://127.0.0.1:5001';

(async () => {
  const browser = await chromium.launch({ channel: 'chromium' });
  const page = await browser.newPage();

  const network = [];
  page.on('response', (r) => {
    const u = r.url();
    if (u.includes('/api/auth/')) network.push(`${r.status()} ${new URL(u).pathname}`);
  });

  await page.goto(`${BASE}/auth/`, { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(800);

  await page.locator('#email').first().fill(`nonexistent-${Date.now()}@example.invalid`);
  await page.locator('#password').first().fill('definitely-not-the-right-password-xyz');
  await page.locator('button[type="submit"], form button').first().click();
  await page.waitForTimeout(2500);

  const state = await page.evaluate(() => {
    const vis = (el) => {
      if (!el) return false;
      const s = window.getComputedStyle(el);
      return s.display !== 'none' && s.visibility !== 'hidden' && s.opacity !== '0';
    };
    const banner = document.getElementById('t2b-mock-banner');
    const errorBox = document.getElementById('auth-error-msg');
    const otp = document.getElementById('view-otp');
    const identify = document.getElementById('view-identify');
    return {
      bannerText: banner ? banner.innerText.replace(/\s+/g, ' ').trim() : null,
      bannerVisible: vis(banner),
      errorText: errorBox ? errorBox.innerText.replace(/\s+/g, ' ').trim() : null,
      errorVisible: vis(errorBox),
      otpVisible: vis(otp),
      identifyVisible: vis(identify),
    };
  });

  console.log('\n─── network (auth calls) ───');
  console.log(network.length ? network.map((n) => '  ' + n).join('\n') : '  (none)');
  console.log('\n─── what the user sees after a WRONG password ───');
  console.log('  banner (mock fallback) :', state.bannerVisible, state.bannerText || '');
  console.log('  error shown            :', state.errorVisible, state.errorText || '');
  console.log('  OTP step shown         :', state.otpVisible);
  console.log('  identify still shown   :', state.identifyVisible);

  const verdicts = [
    ['the user is NOT told "live database unavailable"', !/live database unavailable|backend error|mock fallback/i.test(state.bannerText || '')],
    ['the real error is shown (invalid credentials)', state.errorVisible && /invalid email or password|incorrect|credentials/i.test(state.errorText || '')],
    ['the flow does NOT advance to the OTP step', state.otpVisible === false],
  ];

  console.log('\n─── verdicts ───');
  let failed = 0;
  for (const [label, ok] of verdicts) {
    console.log(`  ${ok ? 'PASS' : 'FAIL'}  ${label}`);
    if (!ok) failed++;
  }
  console.log(`\nRESULT: ${failed === 0 ? 'FIXED — a 401 shows the real error and does not advance.' : `DEFECT still present (${failed} of ${verdicts.length} assertions failed).`}`);

  await browser.close();
  process.exit(failed === 0 ? 0 : 1);
})().catch((e) => { console.error('harness error:', e.message); process.exit(2); });
