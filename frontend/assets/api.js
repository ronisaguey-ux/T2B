/**
 * T2B Engine Frontend API Client
 * Supports dual-mode execution:
 * 1. Live API Mode: Dispatches to /api endpoints with bearer tokens and cookies.
 * 2. Mock Preview Mode (?mock=1 or offline): Intercepts requests and serves full-fidelity demo state.
 */

let _memoryToken = null;

class T2BApiClient {
  constructor() {
    this.baseUrl = "/api";
    this.userKey = "t2b_user_profile";
    this.isMock = new URLSearchParams(window.location.search).get("mock") === "1";
    this._initMockData();
  }

  _initMockData() {
    if (!localStorage.getItem("t2b_mock_leads")) {
      const initialLeads = [
        {
          lead_id: "lead_001",
          created_at: new Date(Date.now() - 1000 * 60 * 14).toISOString(),
          vertical: "roofing",
          quality_tier: "premium",
          quality_score: 96,
          is_unlocked: false,
          phone: "+1 (954) •••-1234",
          email: "d•••••@miamibiz.com",
          name: "David Miller",
          address: "8400 NW 36th St, Doral, FL 33166",
          status: "hot",
          company: "Doral Corporate Plaza LLC",
          service: "TPO Commercial Flat Roof (42,000 sq ft)",
          urgency: "Active water intrusion, urgent contractor dispatch requested"
        },
        {
          lead_id: "lead_002",
          created_at: new Date(Date.now() - 1000 * 60 * 48).toISOString(),
          vertical: "roofing",
          quality_tier: "standard",
          quality_score: 88,
          is_unlocked: true,
          phone: "+1 (305) 555-9876",
          email: "sarah.jenkins@brickellapartments.com",
          name: "Sarah Jenkins",
          address: "1200 Brickell Bay Dr, Miami, FL 33131",
          status: "contacted",
          company: "Brickell Bay Condos",
          service: "Tile Roof Repair & Gutter Restoration",
          urgency: "Budget pre-approved ($18,500), scheduling estimate"
        },
        {
          lead_id: "lead_003",
          created_at: new Date(Date.now() - 1000 * 60 * 120).toISOString(),
          vertical: "roofing",
          quality_tier: "budget",
          quality_score: 74,
          is_unlocked: false,
          phone: "+1 (786) •••-5544",
          email: "m•••••@gmail.com",
          name: "Marcus Vance",
          address: "450 Ocean Dr, Miami Beach, FL 33139",
          status: "new",
          company: "Vance Luxury Residential Estates",
          service: "Standing Seam Metal Roofing ($45,000 budget)",
          urgency: "Ready to sign contract upon inspection"
        }
      ];
      localStorage.setItem("t2b_mock_leads", JSON.stringify(initialLeads));
      localStorage.setItem("t2b_mock_credits", "15");
    }
  }

  getToken() {
    return _memoryToken;
  }

  setToken(token) {
    _memoryToken = token;
  }

  clearToken() {
    _memoryToken = null;
    localStorage.removeItem(this.userKey);
  }

  _getCsrfCookie() {
    const match = document.cookie.match(new RegExp("(^|;\\s*)t2b_csrf=([^;]+)"));
    return match ? decodeURIComponent(match[2]) : "";
  }

  async _request(endpoint, options = {}) {
    if (this.isMock) {
      return this._handleMockRequest(endpoint, options);
    }

    const headers = {
      "Content-Type": "application/json",
      ...(options.headers || {})
    };

    const token = this.getToken();
    if (token) {
      headers["Authorization"] = `Bearer ${token}`;
    }

    const csrf = this._getCsrfCookie();
    if (csrf && options.method && !["GET", "HEAD", "OPTIONS"].includes(options.method.toUpperCase())) {
      headers["X-CSRF-Token"] = csrf;
    }

    try {
      const response = await fetch(`${this.baseUrl}${endpoint}`, {
        ...options,
        headers,
        credentials: "same-origin"
      });

      if (response.status === 401) {
        this.clearToken();
      }

      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.error || `HTTP ${response.status}: ${response.statusText}`);
      }

      return await response.json();
    } catch (err) {
      console.warn(`[API] Live request failed for ${endpoint}:`, err.message);
      // Fallback to mock mode seamlessly if backend is offline
      return this._handleMockRequest(endpoint, options);
    }
  }

  async _handleMockRequest(endpoint, options) {
    console.log(`[API Mock] ${options.method || "GET"} ${endpoint}`);
    await new Promise(r => setTimeout(r, 200)); // Simulated network latency

    if (endpoint === "/plans") {
      return {
        status: "success",
        currency: "USD",
        plans: [
          { tier_id: "free", name: "Free Tier", monthly_price_usd: 0, features: ["1 free lead ($10 or $30 value)", "75% off $80 premium leads"] },
          { tier_id: "starter_5x10", name: "Starter Tier", monthly_price_usd: 20, features: ["5 x $10 verified leads/mo", "SMS outreach automation", "50% savings vs pay-per-use"] },
          { tier_id: "starter_5x30", name: "Growth Tier", monthly_price_usd: 50, features: ["5 x $30 standard commercial leads", "Full Telegram bot dispatch", "Instant push alerts"] },
          { tier_id: "pro_5x80", name: "Pro Enterprise", monthly_price_usd: 150, features: ["5 x $80 high-ticket enterprise contracts", "Autonomous AI qualification", "Dedicated priority routing"] }
        ],
        lead_quality_tiers: [
          { tier: "budget", price_usd: 10 },
          { tier: "standard", price_usd: 30 },
          { tier: "premium", price_usd: 80 }
        ]
      };
    }

    if (endpoint === "/auth/login" || endpoint === "/auth/register") {
      const body = JSON.parse(options.body || "{}");
      const token = "mock_jwt_token_" + Date.now();
      this.setToken(token);
      return {
        success: true,
        token,
        contractor: {
          contractor_id: "demo_contractor_1",
          email: body.email || "demo@t2b.test",
          business_name: body.business_name || "Apex Roofing Pros",
          credit_balance: parseInt(localStorage.getItem("t2b_mock_credits") || "15", 10)
        }
      };
    }

    if (endpoint === "/auth/me") {
      return {
        contractor_id: "demo_contractor_1",
        email: "demo@t2b.test",
        business_name: "Apex Roofing Pros",
        credit_balance: parseInt(localStorage.getItem("t2b_mock_credits") || "15", 10)
      };
    }

    if (endpoint.startsWith("/leads") && !endpoint.includes("/unlock") && !endpoint.includes("/action")) {
      const leads = JSON.parse(localStorage.getItem("t2b_mock_leads") || "[]");
      if (endpoint === "/leads") {
        return { leads, count: leads.length };
      }
      const id = endpoint.split("/")[2];
      const lead = leads.find(l => l.lead_id === id);
      return lead || { error: "Lead not found" };
    }

    if (endpoint.includes("/unlock")) {
      const id = endpoint.split("/")[2];
      const leads = JSON.parse(localStorage.getItem("t2b_mock_leads") || "[]");
      let credits = parseInt(localStorage.getItem("t2b_mock_credits") || "15", 10);
      
      if (credits < 1) {
        throw new Error("Insufficient credits. Please purchase a credit pack.");
      }

      credits -= 1;
      localStorage.setItem("t2b_mock_credits", credits.toString());

      const target = leads.find(l => l.lead_id === id);
      if (target) {
        target.is_unlocked = true;
        target.teaser = false;
        target.phone = "+1 (954) 555-1234";
        target.email = "david.miller@biscaynebay.com";
        target.contact = "David Miller";
        localStorage.setItem("t2b_mock_leads", JSON.stringify(leads));
      }

      return {
        success: true,
        message: "Lead unlocked successfully (1 credit deducted)",
        credits_remaining: credits,
        lead: target
      };
    }

    if (endpoint === "/usage") {
      return {
        contractor_id: "demo_contractor_1",
        metrics: { sms_sent: 42, telegram_upgraded: 33, sms_to_tg_conversion_rate: 0.785 },
        daily_budget: {
          llm_tokens_used: 12450,
          llm_tokens_cap: 50000,
          sms_sends_used: 42,
          sms_sends_cap: 100,
          telegram_sends_used: 118,
          telegram_sends_cap: 500
        }
      };
    }

    if (endpoint === "/settings") {
      return {
        contractor_id: "demo_contractor_1",
        business_name: "Apex Roofing Pros",
        email: "demo@t2b.test",
        phone: "+13055551234",
        telegram_bot_connected: true,
        telegram_bot_username: "t2b_sales_bot",
        twilio_configured: true,
        agent_mode: "auto"
      };
    }

    return { status: "ok" };
  }

  /* Public API Methods */
  getPlans() { return this._request("/plans"); }
  getLeads(status = "") { return this._request(`/leads${status ? `?status=${status}` : ""}`); }
  getLead(id) { return this._request(`/leads/${id}`); }
  unlockLead(id) { return this._request(`/leads/${id}/unlock`, { method: "POST" }); }
  takeAction(id, action) { return this._request(`/leads/${id}/action`, { method: "POST", body: JSON.stringify({ action }) }); }
  login(email, password) { return this._request("/auth/login", { method: "POST", body: JSON.stringify({ email, password }) }); }
  register(payload) { return this._request("/auth/register", { method: "POST", body: JSON.stringify(payload) }); }
  requestOtp(target, channel = "sms") { return this._request("/auth/request-otp", { method: "POST", body: JSON.stringify({ target, channel }) }); }
  verifyOtp(target, code) { return this._request("/auth/verify-otp", { method: "POST", body: JSON.stringify({ target, code }) }); }
  getMe() { return this._request("/auth/me"); }
  getUsage() { return this._request("/usage"); }
  getSettings() { return this._request("/settings"); }
  updateSettings(data) { return this._request("/settings", { method: "POST", body: JSON.stringify(data) }); }
}

window.api = new T2BApiClient();
