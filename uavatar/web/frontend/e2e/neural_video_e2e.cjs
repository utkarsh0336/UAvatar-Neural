// UAV-NEURAL-001 local end-to-end: real browser (Edge), fake microphone = WAV question, real Nancy bridge worker,
// real OpenTalking/QuickTalk renderer. Checks: neural engine chosen, Nancy's live video plays (frames advance), her
// voice arrives in the same WebRTC stream, the question is heard and answered, captions, save, end + GPU slot freed.
// Usage: node e2e/neural_video_e2e.js <question.wav> <outDir>
const { chromium } = require('playwright-core');
const [wav, outDir] = process.argv.slice(2);
const T0 = Date.now(); const t = () => ((Date.now() - T0) / 1000).toFixed(1) + 's';
const ok = (m) => console.log(`PASS ${t()} ${m}`); const bad = (m) => { console.log(`FAIL ${t()} ${m}`); process.exitCode = 1 };
const BASE = 'http://127.0.0.1:5173';
async function roles(p) { return p.$$eval('[data-line]', xs => xs.map(x => x.getAttribute('data-line'))).catch(() => []) }
(async () => {
  const b = await chromium.launch({ channel: 'msedge', headless: true, args: ['--use-fake-ui-for-media-stream',
    '--use-fake-device-for-media-stream', `--use-file-for-fake-audio-capture=${wav}`, '--autoplay-policy=no-user-gesture-required'] });
  const ctx = await b.newContext({ viewport: { width: 1600, height: 950 }, permissions: ['microphone'] });
  const p = await ctx.newPage(); p.on('dialog', d => d.accept());
  await p.goto(`${BASE}/login`);
  await p.fill('#email', 'demo@example.com'); await p.fill('#password', process.env.E2E_PASSWORD); await p.click('button[type=submit]');
  await p.waitForURL('**/dashboard'); ok('login');
  await p.goto(`${BASE}/video`); await p.click('text=Start Chat'); await p.waitForURL('**/video/session/**');
  const sid = p.url().split('/').pop(); ok(`video session ${sid}`);
  const s = await p.evaluate(async id => (await fetch(`/api/v1/sessions/${id}`, { credentials: 'include' })).json(), sid);
  s.capabilities && s.capabilities.engine === 'neural' ? ok('engine = neural (no Unreal started)') : bad(`engine = ${JSON.stringify(s.capabilities)}`);
  // Nancy's live video: frames must advance and the stream must carry her audio track
  const v = await p.waitForFunction(() => { const e = document.querySelector('video[aria-label="Live Nancy video"]');
    return e && e.videoWidth > 0 && e.currentTime > 0.5 ? { w: e.videoWidth, h: e.videoHeight } : null }, null, { timeout: 120000 })
    .then(h => h.jsonValue(), () => null);
  v ? ok(`live neural video playing ${v.w}x${v.h}`) : bad('no live video');
  const tracks = await p.evaluate(() => { const e = document.querySelector('video[aria-label="Live Nancy video"]');
    const st = e && e.srcObject; return st ? st.getTracks().map(x => `${x.kind}:${x.readyState}`) : [] });
  tracks.includes('audio:live') && tracks.includes('video:live') ? ok(`one WebRTC stream: ${tracks.join(', ')}`) : bad(`tracks ${tracks}`);
  const t1 = await p.evaluate(() => document.querySelector('video[aria-label="Live Nancy video"]').currentTime);
  await p.waitForTimeout(2000);
  const t2 = await p.evaluate(() => document.querySelector('video[aria-label="Live Nancy video"]').currentTime);
  t2 - t1 > 1.5 ? ok(`video advances ${(t2 - t1).toFixed(2)} s in 2 s`) : bad(`video stalled (${(t2 - t1).toFixed(2)} s)`);
  // measure REAL sound energy in Nancy's WebRTC audio track (a live track can still be silent)
  await p.evaluate(() => { const e = document.querySelector('video[aria-label="Live Nancy video"]');
    const ac = new AudioContext(); const an = ac.createAnalyser(); an.fftSize = 2048;
    ac.createMediaStreamSource(e.srcObject).connect(an); const buf = new Float32Array(an.fftSize);
    window.__voice = { peak: 0, loudMs: 0 };
    setInterval(() => { an.getFloatTimeDomainData(buf); let s = 0; for (const x of buf) s += x * x;
      const rms = Math.sqrt(s / buf.length); window.__voice.peak = Math.max(window.__voice.peak, rms);
      if (rms > 0.02) window.__voice.loudMs += 50 }, 50) });
  if (process.env.E2E_GREETING_ONLY) {             // silent mic: Nancy must greet by herself, audibly, with lip-sync
    let g = '';
    for (let i = 0; i < 60 && !g; i++) {
      g = await p.$$eval('[data-line="assistant"]', xs => xs.map(x => x.textContent).join(' ')).catch(e => { console.log('eval error', e.message); return '' });
      if (!g) await p.waitForTimeout(1000);
    }
    await p.waitForTimeout(3000);
    g = await p.$$eval('[data-line="assistant"]', xs => xs.map(x => x.textContent).join(' '));
    /Nancy/.test(g) ? ok(`greeting shown: ${g.slice(0, 100)}`) : bad(`no greeting: [${g.slice(0, 160)}]`);
    await p.waitForTimeout(7000);
    const gv = await p.evaluate(() => window.__voice);
    gv.loudMs >= 1000 ? ok(`greeting audible: ${(gv.loudMs / 1000).toFixed(1)} s, peak RMS ${gv.peak.toFixed(3)}`) : bad(`greeting not audible (${gv.loudMs} ms)`);
    await p.screenshot({ path: `${outDir}/neural_greeting.png` });
    await p.click('button[aria-label="End Session"]'); await p.waitForURL('**/video'); ok('ended');
    await b.close(); return;
  }
  // the fake microphone asks the question; Nancy must hear and answer it (transcript + captions)
  let r = [];
  for (let i = 0; i < 150; i++) { r = await roles(p); if (r.includes('user') && r.includes('assistant')) break; await p.waitForTimeout(1000) }
  r.includes('user') && r.includes('assistant') ? ok(`heard + answered (${r.length} transcript lines)`) : bad(`transcript ${r}`);
  const lines = await p.$$eval('[data-line]', xs => xs.map(x => `${x.getAttribute('data-line')}: ${x.textContent.slice(0, 90)}`));
  console.log(lines.join('\n'));
  const answer = lines.filter(l => l.startsWith('assistant')).join(' ');
  /isn't available|not available|could not|cannot check/i.test(answer) ? bad('answer says knowledge/service unavailable') : ok('answer is substantive');
  await p.waitForTimeout(8000);
  const full = await p.$$eval('[data-line="assistant"]', xs => xs.map(x => x.textContent).join(' | '));
  console.log(`assistant (full): ${full.slice(0, 400)}`);
  /isn't available|not available|cannot check/i.test(full) ? bad('full answer says knowledge unavailable') : ok('full answer is substantive');
  const voice = await p.evaluate(() => window.__voice);
  voice.loudMs >= 1000 ? ok(`Nancy audible in the WebRTC stream: ${(voice.loudMs / 1000).toFixed(1)} s of speech, peak RMS ${voice.peak.toFixed(3)}`)
    : bad(`Nancy NOT audible (loud ${voice.loudMs} ms, peak RMS ${voice.peak.toFixed(4)})`);
  await p.screenshot({ path: `${outDir}/neural_video_call.png` });
  const decoded = await p.evaluate(() => { const e = document.querySelector('video[aria-label="Live Nancy video"]');
    const q = e.getVideoPlaybackQuality ? e.getVideoPlaybackQuality() : null; return q ? { total: q.totalVideoFrames, dropped: q.droppedVideoFrames } : null });
  if (decoded) console.log(`frames decoded ${decoded.total}, dropped ${decoded.dropped}`);
  await p.click('button[aria-label="Save"]');
  await p.waitForFunction(() => [...document.querySelectorAll('[role=status]')].some(e => e.textContent.trim() === 'Saved'), null, { timeout: 15000 })
    .then(() => ok('saved'), () => bad('save'));
  await p.click('button[aria-label="End Session"]'); await p.waitForURL('**/video'); ok('ended');
  // GPU slot released: a new neural video call can start at once
  await p.click('text=Start Chat'); await p.waitForURL('**/video/session/**').then(() => ok('second call starts (slot was freed)'), () => bad('slot not freed'));
  await p.click('button[aria-label="End Session"]').catch(() => {});
  await b.close();
})().catch(e => { console.log('FAIL', e.message); process.exitCode = 1 });
