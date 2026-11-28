// UAV-017 e2e: voice page indicator stages, then video page camera on -> frames -> spoken visual question -> reply,
// camera off. Fake camera = browser test pattern (no person), fake mic = WAV. Usage: node camera_e2e.js <wav> <outdir>
const { chromium } = require('playwright-core');
const [wav, outDir] = process.argv.slice(2);
const T0 = Date.now(); const t = () => ((Date.now() - T0) / 1000).toFixed(0) + 's';
const ok = m => console.log(`PASS ${t()} ${m}`); const bad = m => { console.log(`FAIL ${t()} ${m}`); process.exitCode = 1 };
(async () => {
  const b = await chromium.launch({ channel: 'msedge', headless: !process.env.HEADED, args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', `--use-file-for-fake-audio-capture=${wav}`, '--autoplay-policy=no-user-gesture-required'] });
  const ctx = await b.newContext({ viewport: { width: 1600, height: 950 }, permissions: ['microphone', 'camera'] });
  const p = await ctx.newPage();
  await p.addInitScript(() => {           // keep WebRTC peer connections (player iframe) for audio stats
    const O = window.RTCPeerConnection; if (!O) return
    window.__pcs = []; window.RTCPeerConnection = function (...a) { const pc = new O(...a); window.__pcs.push(pc); return pc }
    window.RTCPeerConnection.prototype = O.prototype
  })
  await p.addInitScript(() => {           // record every status text the chat panel shows
    window.__stages = new Set()
    new MutationObserver(() => document.querySelectorAll('aside [role=status]').forEach(e => window.__stages.add(e.textContent.trim()))).observe(document, { subtree: true, childList: true, characterData: true })
  })
  let frames = 0; p.on('request', r => { if (r.url().endsWith('/frame')) frames++ })
  await p.goto('http://127.0.0.1:5173/login'); await p.fill('#email', 'demo@example.com'); await p.fill('#password', process.env.E2E_PASSWORD);
  await p.click('button[type=submit]'); await p.waitForURL('**/dashboard');
  await p.goto('http://127.0.0.1:5173/video'); await p.click('text=Start Chat'); await p.waitForURL('**/video/session/**');
  await p.waitForSelector('iframe[title="Live Nancy video"]', { timeout: 240000 });
  await p.click('button[aria-label="Camera"]');
  await p.waitForFunction(() => { const v = document.querySelector('video[aria-label="Your camera preview"]'); return v && v.videoWidth > 0 }, null, { timeout: 15000 })
    .then(() => ok('camera preview on'), () => bad('camera preview'));
  let reply = '';
  for (let i = 0; i < 150 && !reply; i++) { reply = await p.$$eval('[data-line=assistant]', xs => xs.map(x => x.textContent).join(' ')).catch(() => ''); await p.waitForTimeout(1000) }
  frames > 3 ? ok(`frames sent: ${frames}`) : bad(`frames sent: ${frames}`);
  reply ? ok(`Nancy answered the visual question: "${reply.slice(0, 160)}"`) : bad('no reply');
  const fr = await (await p.$('iframe[title="Live Nancy video"]')).contentFrame();
  const a = await fr.evaluate(async () => { let bytes = 0, energy = 0
    for (const pc of window.__pcs || []) (await pc.getStats()).forEach(r => { if (r.type === 'inbound-rtp' && r.kind === 'audio') { bytes += r.bytesReceived || 0; energy += r.totalAudioEnergy || 0 } })
    return { bytes, energy } }).catch(() => ({ bytes: 0, energy: 0 }));
  a.energy > 0 ? ok(`Nancy's voice arrives in the video stream (${a.bytes} bytes, energy ${a.energy.toFixed(3)})`) : bad(`no audible audio in the video stream (${JSON.stringify(a)})`);
  const st = await p.evaluate(() => [...window.__stages]); console.log('stages seen:', JSON.stringify(st));
  st.some(s => s.startsWith('Nancy is thinking')) ? ok('indicator shown from real events') : bad('indicator not seen');
  await p.screenshot({ path: `${outDir}/e2e_camera.png` });
  await p.click('button[aria-label="Camera off"]');
  const live = await p.evaluate(() => !!document.querySelector('video[aria-label="Your camera preview"]').srcObject);
  !live ? ok('camera stopped') : bad('camera still on');
  await p.click('button[aria-label="End Session"]'); await p.waitForURL('**/video'); ok('ended');
  await b.close();
})().catch(e => { bad(e.message); process.exit(1) });
