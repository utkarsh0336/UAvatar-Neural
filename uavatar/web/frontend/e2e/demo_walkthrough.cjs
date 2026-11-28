// Visible walkthrough for the owner: opens Edge on screen, logs in as the demo user, shows each screen, then starts a
// live neural video call. The microphone is a recorded question (WAV), so Nancy greets, hears it and answers aloud.
// The window stays open until you close it.  Usage: node e2e/demo_walkthrough.cjs <question.wav>
const { chromium } = require('playwright-core');
const wav = process.argv[2];
const BASE = 'http://127.0.0.1:5173';
const banner = async (p, text) => p.evaluate(t => {
  let d = document.getElementById('__demo'); if (!d) { d = document.createElement('div'); d.id = '__demo'; document.body.appendChild(d) }
  d.textContent = t; Object.assign(d.style, { position: 'fixed', left: '50%', bottom: '18px', transform: 'translateX(-50%)', zIndex: 99999,
    background: 'rgba(79,70,229,.95)', color: '#fff', padding: '10px 18px', borderRadius: '999px', font: '600 15px system-ui', boxShadow: '0 6px 24px rgba(0,0,0,.35)' })
}, text).catch(() => {});
(async () => {
  const b = await chromium.launch({ channel: 'msedge', headless: false, slowMo: 120,
    args: ['--start-maximized', '--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream',
      `--use-file-for-fake-audio-capture=${wav}`, '--autoplay-policy=no-user-gesture-required'] });
  const ctx = await b.newContext({ viewport: null, permissions: ['microphone', 'camera'] });
  const p = await ctx.newPage(); p.on('dialog', d => d.accept());
  const step = async (path, text, ms = 4500) => { await p.goto(BASE + path); await p.waitForTimeout(800); await banner(p, text); await p.waitForTimeout(ms) };
  await p.goto(`${BASE}/login`); await banner(p, 'Login (docs_web design) — signing in as the demo user'); await p.waitForTimeout(3000);
  await p.fill('#email', 'demo@example.com'); await p.fill('#password', process.env.E2E_PASSWORD); await p.click('button[type=submit]');
  await p.waitForURL('**/dashboard'); await banner(p, 'Dashboard'); await p.waitForTimeout(3500);
  await step('/voice', 'Voice setup — 5 expert cards, Start under Language, devices folded below')
  await step('/notifications', 'Notifications — fixed top bar ("Ask AI" on one line)', 3500)
  await step('/help', 'Help Center — "Still need help?" in one row', 3500)
  await step('/profile', 'Profile — toggle switches, real "AI Conversations" count', 3500)
  await step('/video', 'Video picker — Nancy is now the OpenTalking Nurse Nancy', 4000)
  await banner(p, 'Starting a live neural video call (QuickTalk on your RTX 3050)…');
  await p.click('text=Start Chat'); await p.waitForURL('**/video/session/**');
  await p.waitForFunction(() => { const e = document.querySelector('video[aria-label="Live Nancy video"]'); return e && e.videoWidth > 0 }, null, { timeout: 120000 }).catch(() => {});
  await banner(p, 'Live: Nancy greets you, then answers the recorded question from the SPM knowledge base');
  for (let i = 0; i < 90; i++) {
    const t = await p.$$eval('[data-line="assistant"]', xs => xs.length).catch(() => 0);
    if (t >= 2) break; await p.waitForTimeout(1000)
  }
  await p.waitForTimeout(20000);
  await banner(p, 'Demo done — the call stays open: speak to Nancy, or press End Session / close this window');
})().catch(e => console.log('FAIL', e.message));
