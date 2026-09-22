/**
 * repro_consumer_form.js — CONV-02 (critical)
 *
 * consumer.html is the product's consumer-facing lead capture form — the front
 * door through which every lead enters. It renders a 3-step wizard, a TCPA
 * consent checkbox (checked by default), and a success state reading
 * "AI reply dispatched in 3.8s · transcript saved".
 *
 * frontend/assets/js/consumer.js:36 submitForm() calls no fetch, no api(), no
 * XHR, no form.submit(). It hides the steps and reveals the success markup.
 *
 * This harness drives the wizard through the page's OWN inline handlers
 * (nextStep/prevStep/submitForm) and counts every network request the page
 * makes after the final submit.
 */
const { chromium } = require('/home/roni/Roni_workspace/helpotron/web/node_modules/playwright');

const BASE = process.env.T2B_BASE || 'http://127.0.0.1:5001';
const STATIC = /\.(css|js|svg|png|jpe?g|woff2?|ico)(\?|$)/i;

(async () => {
  const browser = await chromium.launch({ channel: 'chromium' });
  const page = await browser.newPage();

  const requests = [];
  page.on('request', (r) => requests.push({ method: r.method(), url: r.url() }));

  await page.goto(`${BASE}/consumer.html`, { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(900);

  const visibleStep = () =>
    page.evaluate(() => {
      const el = [...document.querySelectorAll('.form-step')].find(
        (s) => s.dataset.step && window.getComputedStyle(s).display !== 'none'
      );
      return el ? el.dataset.step : null;
    });

  const fillVisible = async () => {
    // Fill only the inputs on the step currently on screen.
    const res = await page.evaluate(() => {
      const step = [...document.querySelectorAll('.form-step')].find(
        (s) => s.dataset.step && window.getComputedStyle(s).display !== 'none'
      );
      if (!step) return null;
      const out = {};
      step.querySelectorAll('input').forEach((i) => {
        if (i.type === 'text' && /name/i.test(i.placeholder || '')) { i.value = 'Jordan Repro'; out.name = true; }
        else if (i.type === 'tel') { i.value = '+15125550188'; out.phone = true; }
        else if (/zip/i.test(i.placeholder || '')) { i.value = '78701'; out.zip = true; }
        else if (i.type === 'checkbox') { out.consent = i.checked; }
      });
      return out;
    });
    return res;
  };

  const walk = async (label) => {
    const before = await visibleStep();
    const filled = await fillVisible();
    // the step's own advance control
    await page.evaluate(() => window.nextStep && window.nextStep());
    await page.waitForTimeout(500);
    const after = await visibleStep();
    console.log(`  step ${before} -> ${after}` + (filled ? `  (filled: ${Object.keys(filled).join(',')})` : ''));
  };

  console.log('─── walking the wizard via the page\'s own handlers ───');
  await walk();
  await walk();

  // Step 3: fill, then submit for real.
  const step3 = await fillVisible();
  console.log('  step 3 fields filled:', JSON.stringify(step3));

  const consentChecked = await page.evaluate(() => {
    const c = document.querySelector('input[type="checkbox"]');
    return c ? c.checked : null;
  });

  const beforeSubmit = requests.length;
  await page.evaluate(() => window.submitForm && window.submitForm());
  await page.waitForTimeout(2500);

  const state = await page.evaluate(() => {
    const vis = (el) => {
      if (!el) return false;
      const s = window.getComputedStyle(el);
      return s.display !== 'none' && s.visibility !== 'hidden' && s.opacity !== '0';
    };
    const succ = document.getElementById('success-state');
    return {
      successVisible: vis(succ),
      successText: succ ? succ.innerText.replace(/\s+/g, ' ').trim() : null,
    };
  });

  const after = requests.slice(beforeSubmit).filter((r) => !STATIC.test(r.url));

  console.log('\n─── network requests caused by SUBMIT (non-static) ───');
  console.log(after.length ? after.map((r) => `  ${r.method} ${r.url}`).join('\n') : '  NONE — nothing left the browser');

  console.log('\n─── what the consumer is told ───');
  console.log('  consent checkbox checked :', consentChecked);
  console.log('  success state visible    :', state.successVisible);
  console.log('  success text             :', state.successText);

  const verdicts = [
    ['submit causes ZERO data requests (no lead, no SMS, no consent record)', after.length === 0],
    ['a success state is shown anyway', state.successVisible === true],
    ['the success text claims work that never happened', !!state.successText && /dispatched|saved|3\.8/i.test(state.successText)],
  ];

  console.log('\n─── verdicts ───');
  let hits = 0;
  for (const [label, ok] of verdicts) {
    console.log(`  ${ok ? 'CONFIRMED' : 'not seen '}  ${label}`);
    if (ok) hits++;
  }
  console.log(`\n${hits >= 2
    ? 'RESULT: DEFECT CONFIRMED — the consumer form transmits nothing and reports success.'
    : 'RESULT: not reproduced (check step navigation / server port).'}`);

  await browser.close();
  process.exit(hits >= 2 ? 0 : 1);
})().catch((e) => { console.error('harness error:', e.message); process.exit(2); });
