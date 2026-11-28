// Capture UI screens at the docs_web reference sizes for visual comparison (writes to qa/captures/, never docs_web/).
// Usage: node e2e/capture_screens.cjs <outDir> [question.wav]   (the WAV drives the fake mic for the voice session)
const { chromium } = require('playwright-core');
const out = process.argv[2] || 'qa/captures';
const wav = process.argv[3];
const BASE = 'http://127.0.0.1:5173';
const shots = [
  ['video_picker', '/video', 1768, 1088],
  ['voice_setup', '/voice', 1562, 970],
  ['notifications', '/notifications', 1065, 649],
  ['help', '/help', 1234, 1566],
  ['profile', '/profile', 1236, 1194],
  ['dashboard', '/dashboard', 1600, 950],
];
(async () => {
  const args = ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', '--autoplay-policy=no-user-gesture-required'];
  if (wav) args.push(`--use-file-for-fake-audio-capture=${wav}`);
  const b = await chromium.launch({ channel: 'msedge', headless: true, args });
  const ctx = await b.newContext({ viewport: { width: 1600, height: 950 }, permissions: ['microphone'] });
  const p = await ctx.newPage(); p.on('dialog', d => d.accept());
  await p.goto(`${BASE}/login`);
  await p.fill('#email', 'demo@example.com'); await p.fill('#password', process.env.E2E_PASSWORD); await p.click('button[type=submit]');
  await p.waitForURL('**/dashboard');
  for (const [name, path, w, h] of shots) {
    await p.setViewportSize({ width: w, height: h });
    await p.goto(BASE + path); await p.waitForTimeout(1200);
    await p.screenshot({ path: `${out}/${name}.png` });
    console.log('captured', name);
  }
  if (wav) {                                        // live voice session (refs image(8) and Animated(1))
    await p.setViewportSize({ width: 1514, height: 948 });
    await p.goto(`${BASE}/voice`); await p.click('text=Start Voice Chat with Nancy');
    await p.waitForURL('**/voice/session/**');
    for (let i = 0; i < 60; i++) { if ((await p.$$('[data-line="assistant"]')).length) break; await p.waitForTimeout(1000) }
    await p.waitForTimeout(2500);
    await p.screenshot({ path: `${out}/voice_session.png` }); console.log('captured voice_session');
    await p.click('button[aria-label="Hide"]'); await p.waitForTimeout(600);
    await p.screenshot({ path: `${out}/voice_session_hidden.png` }); console.log('captured voice_session_hidden');
    await p.click('button[aria-label="End"]').catch(() => {});
  }
  await b.close();
})().catch(e => { console.log('FAIL', e.message); process.exitCode = 1 });
