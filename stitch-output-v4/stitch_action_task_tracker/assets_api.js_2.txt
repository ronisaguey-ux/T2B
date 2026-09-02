/**
 * T2B Engine Shared API Layer
 * Modes: ?mock=1 (default), real (/api/...), fallback-to-mock
 */

const API_CONFIG = {
  mock: new URLSearchParams(window.location.search).get('mock') !== '0',
  latency: [300, 900]
};

async function api(path, options = {}) {
  const isMock = API_CONFIG.mock;
  
  if (!isMock) {
    try {
      const response = await fetch(path, {
        ...options,
        credentials: 'same-origin'
      });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      return await response.json();
    } catch (err) {
      console.warn(`API: Fallback to mock for ${path}`, err);
    }
  }

  // Mock Latency
  const delay = Math.floor(Math.random() * (API_CONFIG.latency[1] - API_CONFIG.latency[0])) + API_CONFIG.latency[0];
  await new Promise(r => setTimeout(r, delay));

  const MOCK_DATA = {
    '/api/config': {
      plans: [
        { id: 'starter', name: 'Starter', price: 5, credits: 3, per_lead: 1.67 },
        { id: 'growth', name: 'Growth', price: 15, credits: 10, per_lead: 1.50, popular: true },
        { id: 'pro', name: 'Pro', price: 50, credits: 40, per_lead: 1.25 }
      ],
      trial: { days: 7, credits: 3, card_required: false },
      variant: 'A'
    },
    '/api/billing': {
      in_trial: true,
      days_left: 4,
      credits_left: 3,
      plan: null,
      transactions: [
        { date: '2026-08-28', event: 'Trial started', delta: 3, usd: 0 }
      ]
    },
    '/api/metrics': {
      leads_in: { val: 41, delta: 12 },
      unlocked: { val: 8, delta: 5.4 },
      reply_p50: 272, // 4:32
      cost_per_unlock: 1.02,
      credits: 4,
      funnel: [
        { label: 'Sourcing', n: 100, pct: 100 },
        { label: 'Outreach', n: 92, pct: 92 },
        { label: 'First reply', n: 74, pct: 80 },
        { label: 'Qualified', n: 62, pct: 83 },
        { label: 'TG upgrade', n: 45, pct: 72 },
        { label: 'Buy intent', n: 21, pct: 46 },
        { label: 'Payment', n: 12, pct: 57 },
        { label: 'Unlocked', n: 8, pct: 66 }
      ]
    },
    '/api/leads': [
      { id: 'L-1042', score: 92, band: 'hot', status: 'new', unread: true, recency_min: 10, facts: '2,400 sq ft roof · leak now', facts_chips: [{label: '2,400 sq ft', conf: 92}, {label: 'leak now', conf: 98}] },
      { id: 'L-1041', score: 65, band: 'warm', status: 'new', unread: false, recency_min: 120, facts: 'Roof replacement · 5000 sq ft', facts_chips: [{label: 'Roof replacement', conf: 95}] },
      { id: 'L-1040', score: 32, band: 'nurture', status: 'new', unread: false, recency_min: 1440, facts: 'Just curious about pricing' },
      { id: 'L-1039', score: 88, band: 'hot', status: 'unlocked', unread: false, recency_min: 2880, facts: 'Storm damage · North Austin' },
      { id: 'L-1038', score: 71, band: 'hot', status: 'disputed', unread: false, recency_min: 4320, facts: 'Old shingles · leaking' },
      { id: 'L-1037', score: 45, band: 'warm', status: 'new', needs_review: true, facts: 'Needs human review' }
    ],
    '/api/leads/L-1042': {
        thread: [
            { dir: 'in', body: 'hi my roof is leaking in the back corner', ms: 0 },
            { dir: 'out', body: 'Got it — sorry about the leak. Quick question while I check your area: about how big is the roof (sq ft) and how old is it?', ms: 3000, tier: 'deepseek-v4-flash', conf: 0.92 },
            { dir: 'in', body: 'around 2400 sq ft, built 2014 maybe', ms: 120000 },
            { dir: 'out', body: '2,400 sq ft, ~12 years old, active leak. A licensed roofer can confirm a window this week.', ms: 4000, tier: 'deepseek-v4-flash', conf: 0.95 }
        ],
        score_json: {
            factors: [
                { signal: 'Project size', points: 15, max: 20, evidence: 'around 2400' },
                { signal: 'Urgency', points: 15, max: 15, evidence: 'leaking in the back corner' }
            ],
            computed: 92
        },
        slots: {
            sqft: { value: '2400', conf: 92 },
            roof_age: { value: '12', conf: 85 },
            leak_now: { value: 'true', conf: 98 }
        },
        contact: { locked: true, phone: '+1 ••• ••• ••••', address: '•••• •••••• •••, Austin TX' }
    },
    '/api/steps': [
        { id: 'account', done: true },
        { id: 'verified', done: true },
        { id: 'credits', done: true },
        { id: 'unlock', done: false },
        { id: 'text', done: false },
        { id: 'hot', done: false }
    ],
    '/api/experiments': { key: 'pricing-v2', variant: 'A', enrolled: true }
  };

  return MOCK_DATA[path] || { ok: true };
}

api.applyExperiment = (key, el) => {
  const variant = new URLSearchParams(window.location.search).get('variant') || 'A';
  if (el) el.setAttribute('data-variant', variant);
  return variant;
};

export default api;