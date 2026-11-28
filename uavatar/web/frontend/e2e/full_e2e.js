// Local end-to-end: real browser (Edge), fake microphone = WAV question, real Nancy workers.
const { chromium } = require('playwright-core');
const [wav, outDir] = process.argv.slice(2);
const T0 = Date.now(); const t = () => ((Date.now() - T0) / 1000).toFixed(0) + 's';
const ok = (m) => console.log(`PASS ${t()} ${m}`); const bad = (m) => { console.log(`FAIL ${t()} ${m}`); process.exitCode = 1 };
async function roles(p) { return p.$$eval('[data-line]', xs => xs.map(x => x.getAttribute('data-line'))).catch(() => []) }
async function waitLines(p, n, secs) { for (let i = 0; i < secs; i++) { const r = await roles(p); if (r.includes('user') && r.includes('assistant') && r.length >= n) return r.length; await p.waitForTimeout(1000) } const r = await roles(p); return r.includes('user') && r.includes('assistant') ? r.length : 0 }  // no Nancy reply = fail
(async () => {
  const b = await chromium.launch({ channel: 'msedge', headless: true, args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', `--use-file-for-fake-audio-capture=${wav}`, '--autoplay-policy=no-user-gesture-required'] });
  const ctx = await b.newContext({ viewport: { width: 1600, height: 950 }, permissions: ['microphone'] });
  const p = await ctx.newPage(); p.on('dialog', d => d.accept());
  await p.goto('http://127.0.0.1:5173/login');
  await p.fill('#email', 'demo@example.com'); await p.fill('#password', process.env.E2E_PASSWORD); await p.click('button[type=submit]');
  await p.waitForURL('**/dashboard'); ok('login');
  // ---- voice
  await p.goto('http://127.0.0.1:5173/voice'); await p.click('text=Start Voice Chat with Nancy');
  await p.waitForURL('**/voice/session/**'); ok('voice session created');
  const n = await waitLines(p, 2, 150);
  n >= 2 ? ok(`voice: heard question + Nancy replied (${n} transcript lines)`) : bad(`voice: only ${n} lines`);
  await p.screenshot({ path: `${outDir}/e2e_voice.png` });
  await p.click('button[aria-label="Save"]'); await p.waitForFunction(() => [...document.querySelectorAll('[role=status]')].some(e => e.textContent.trim() === 'Saved'), null, { timeout: 15000 }).then(() => ok('voice: saved'), () => bad('voice: save'));
  await p.click('button[aria-label="End"]'); await p.waitForURL('**/voice'); ok('voice: ended');
  // ---- saved list, open, resume, delete
  await p.goto('http://127.0.0.1:5173/conversations');
  const first = await p.waitForSelector('ul li a[href^="/conversations/"]', { timeout: 15000 }).catch(() => null);
  if (!first) { bad('saved list empty'); } else {
    ok('saved conversation listed'); await first.click(); await p.waitForURL('**/conversations/*');
    await p.waitForSelector('main p', { timeout: 10000 }).catch(() => {}); const msgs = await p.$$eval('main p', ps => ps.length); msgs >= 2 ? ok(`opened: ${msgs} messages`) : bad(`opened: ${msgs} messages`);
    await p.click('text=Resume with Nancy'); await p.waitForURL('**/voice/session/**');
    const r = await waitLines(p, 2, 120); r >= 2 ? ok(`resumed with ${r} earlier lines shown`) : bad(`resume shows ${r} lines`);
    await p.click('button[aria-label="End"]'); await p.waitForURL('**/voice');
    await p.goto('http://127.0.0.1:5173/conversations'); await p.waitForSelector('ul li', { timeout: 15000 });
    const before = await p.$$eval('ul li', x => x.length);
    await p.click('ul li button[aria-label^="Delete"]'); await p.waitForTimeout(1500);
    const after = await p.$$eval('ul li', x => x.length).catch(() => 0);
    after === before - 1 ? ok('deleted permanently') : bad(`delete: ${before} -> ${after}`);
  }
  // ---- video
  await p.goto('http://127.0.0.1:5173/video'); await p.click('text=Start Chat'); await p.waitForURL('**/video/session/**');
  const f = await p.waitForSelector('iframe[title="Live Nancy video"]', { timeout: 240000 }).catch(() => null);
  if (!f) bad('video: player never shown'); else {
    const fr = await f.contentFrame(); let v = null;
    for (let i = 0; i < 60; i++) { v = await fr.evaluate(() => { const x = document.querySelector('video'); return x ? { w: x.videoWidth, t: x.currentTime } : null }).catch(() => null); if (v && v.w > 0 && v.t > 2) break; await p.waitForTimeout(1000) }
    v && v.w > 0 ? ok(`video: live Nancy ${v.w}px playing`) : bad('video: no frames');
    const vn = await waitLines(p, 2, 150); vn >= 2 ? ok(`video: heard question + Nancy replied (${vn} lines)`) : bad(`video: ${vn} transcript lines`);
    await p.screenshot({ path: `${outDir}/e2e_video.png` });
    await p.click('button[aria-label="End Session"]'); await p.waitForURL('**/video'); ok('video: ended');
  }
  await b.close();
})().catch(e => { bad(e.message); process.exit(1) });
