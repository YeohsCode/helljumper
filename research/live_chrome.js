// CUA REPL. Bind a dedicated native Chrome window and a local receipt tab.
// Measure the window-relative web crop independently before starting the stream.
// Navigate/reset Chrome separately. Do not forward Chrome AX data to the planner.
async function runChrome(chrome, relay, id, path, allowedText = null, crop = [1, 88, 1510, 1228], bookmarks = false, timed = false) {
  const [left, top, w, h] = crop;
  const status = relay.playwright.getByRole('status');
  async function guard() {
    const state = await chrome.getAXState({emit: false, disableDiffing: true});
    if (!state.includes('HTML content TravelHub, URL: 127.0.0.1:18523' + path + '\n') ||
        state.includes('toolbar Bookmarks') !== bookmarks || state.includes('container Infobar\n')) {
      throw Error('Chrome window or content changed');
    }
    return state;
  }
  if (await relay.url() !== 'http://127.0.0.1:18524/') throw Error('Unexpected relay');
  await relay.reload();
  await relay.getAXState({emit: false});
  if (await status.innerText({timeout: 2000}) !== id) throw Error('Check trial ID');
  await guard();
  for (let i = 1; i <= 5; i++) {
    await relay.playwright.getByRole('button', {name: 'Continue'}).click({timeout: 3000});
    await relay.getAXState({emit: false});
    for (let n = 0; n < 14; n++) {
      try {
        await status.filter({hasText: /proposal|confirmed|failed|error|cancelled/})
          .waitFor({state: 'visible', timeout: 9000});
        break;
      } catch (e) {
        const label = await status.innerText({timeout: 1200});
        if (label.startsWith('{') || label === 'cancelled') break;
        if (n === 13 || label !== 'waiting') throw e;
      }
    }
    const raw = await status.innerText({timeout: 2000});
    if (raw === 'cancelled' || raw === 'stopping') throw Error('Trial cancelled');
    const msg = JSON.parse(raw);
    const received = Date.now();
    const state = await guard();
    if (msg.status !== 'proposal') return {msg, state};
    if (await status.innerText({timeout: 1200}) !== raw) throw Error('Proposal revoked');
    if (msg.id !== i || !Number.isFinite(msg.at) || Math.abs(Date.now() / 1000 - msg.at) > 2.5) {
      throw Error('Stale or duplicate proposal');
    }
    const started = Date.now();
    if (msg.action === 'CLICK') {
      const pt = msg.args.split(' ').map(Number);
      if (pt.length !== 2 || !pt.every(v => Number.isInteger(v) && v >= 0 && v <= 1000)) {
        throw Error('Invalid normalized point');
      }
      await chrome.click([left + Math.round(pt[0] * (w - 1) / 1000), top + Math.round(pt[1] * (h - 1) / 1000)]);
    } else if (msg.action === 'TYPE' && allowedText && msg.args === allowedText) {
      await chrome.typeText(allowedText);
    } else if (msg.action === 'SCROLL' && ['UP','DOWN'].includes(msg.args)) {
      await chrome.scroll([left + Math.floor(w/2), top + Math.floor(h/2)],msg.args.toLowerCase(),1);
    } else {
      throw Error('Outside scope');
    }
    const completed = Date.now();
    await guard();
    if (timed) {
      const at = Math.round(msg.at * 1000);
      const offsets = [received, started, completed, Date.now()].map(n => n - at);
      await relay.playwright.getByRole('textbox', {name:'Driver timing'})
        .fill(JSON.stringify([i, ...offsets]), {timeout: 1600});
    }
  }
}
