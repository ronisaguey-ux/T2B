import api from '../api.js';

document.addEventListener('DOMContentLoaded', () => {
  const form = document.querySelector('form');
  if (!form) return;

  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    const phoneInput = form.querySelector('input[type="tel"]');
    const phone = phoneInput ? phoneInput.value.trim() : '';
    if (!phone) return;

    try {
      await api('/api/consent', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ phone, consent_type: 'marketing_sms' })
      });
    } catch (err) {
      console.warn('Consent submission warning:', err);
    }
  });
});
