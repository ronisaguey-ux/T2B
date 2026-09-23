/**
 * repro_api_unknown_path.js — CONV-01
 *
 * Proves that api('/api/does-not-exist') REJECTS instead of resolving
 * `{ ok: true }`. The old api.js returned `MOCK_DATA[path] || { ok: true }`,
 * so any caller that checked `if (!res.error)` believed a request to a path
 * the backend does not know had succeeded.
 *
 * Runs with no browser and no server: it imports the real frontend/assets/api.js
 * as an ES module (via a temp .mjs copy, since this repo is CJS-less) with
 * `window.location.search = '?mock=1'` stubbed, then calls the client.
 *
 * Exit 0 = fixed (unknown path rejects). Exit 1 = defect (unknown path
 * resolves {ok:true}). Exit 2 = harness error.
 */
const fs = require('fs');
const os = require('os');
const path = require('path');

(async () => {
  const src = path.join(__dirname, '..', 'frontend', 'assets', 'api.js');
  const mjs = path.join(os.tmpdir(), `api-under-test-${process.pid}.mjs`);
  fs.writeFileSync(mjs, fs.readFileSync(src, 'utf-8'));

  // Stub the browser globals api.js reads at module load / call time.
  globalThis.window = { location: { search: '?mock=1' } };
  // `document` is left undefined on purpose — showMockBanner guards on it.

  let api;
  try {
    api = (await import(`file://${mjs}`)).default;
  } finally {
    fs.unlinkSync(mjs);
  }

  let resolved = null;
  let rejected = null;
  try {
    resolved = await api('/api/does-not-exist');
  } catch (err) {
    rejected = err && err.message ? err.message : String(err);
  }

  console.log('\n─── api("/api/does-not-exist") ───');
  console.log('  resolved to :', JSON.stringify(resolved));
  console.log('  rejected    :', rejected);

  const unknownResolvesOk = resolved !== null && resolved.ok === true;
  const rejectsAsItShould = rejected !== null;

  console.log('\n─── verdict ───');
  if (unknownResolvesOk) {
    console.log('  RESULT: DEFECT — an unknown path resolved {ok:true}, faking success.');
    process.exit(1);
  }
  if (rejectsAsItShould) {
    console.log('  RESULT: FIXED — an unknown path rejects; the caller sees a real error.');
    process.exit(0);
  }
  console.log('  RESULT: neither resolved {ok:true} nor rejected — inconclusive.');
  process.exit(2);
})().catch((e) => { console.error('harness error:', e.message); process.exit(2); });
