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
      unlock_price: 29.80,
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
      { id: 'L-1042', score: 92, band: 'hot', status: 'new', unread: true, recency_min: 10, facts: '2,400 sq ft roof · leak now' },
      { id: 'L-1041', score: 65, band: 'warm', status: 'new', unread: false, recency_min: 120, facts: 'Roof replacement · 5000 sq ft' }
    ]
  };

  return MOCK_DATA[path] || { ok: true };
}

api.applyExperiment = (key, el) => {
  const variant = new URLSearchParams(window.location.search).get('variant') || 'A';
  if (el) el.setAttribute('data-variant', variant);
  return variant;
};

export default api;