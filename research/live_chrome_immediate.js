// CUA REPL. Resume the same iterator promptly after a posted receipt.
// The caller uses the final state only for external scoring, never for planning.
async function* chromeReceipts(chrome, relay, id, path, crop, bookmarks) {
  const [left, top, w, h] = crop;
  const status = relay.playwright.getByRole('status');
  const send = async () => {
    if (await relay.url() !== 'http://127.0.0.1:18524/') throw Error('Unexpected relay');
    await relay.playwright.getByRole('button', {name:'Continue'}).click({timeout:2000});
  };
  const guard = async () => {
    const state = await chrome.getAXState({emit:false, disableDiffing:true});
    const url = state.match(/HTML content TravelHub, URL: 127\.0\.0\.1:18523([^\n]*)\n/)?.[1];
    const filtered = path === '/articles' && /^\/articles\?category=[a-z-]+(?:&subcategory=[a-z-]+)?$/.test(url);
    if ((url !== path && !filtered) || state.includes('toolbar Bookmarks') !== bookmarks ||
        state.includes('container Infobar\n')) throw Error('Window or page changed');
    return state;
  };
  if (!/^\d\d-[ABRN]$/.test(id) || !path.startsWith('/') ||
      !crop.every(Number.isInteger) || !(w > 0 && h > 0 && left >= 0 && top >= 0)) throw Error('Invalid run');
  if (await relay.url() !== 'http://127.0.0.1:18524/') throw Error('Unexpected relay');
  await relay.reload();
  await relay.getAXState({emit:false});
  if (await status.innerText({timeout:2000}) !== id) throw Error('Unexpected run');
  await guard();
  await send(); // Start once. Resume by reading the pending response, never by posting again.
  let scrolled = false;
  for (let i = 1; i <= 6; i++) {
    await relay.getAXState({emit:false});
    const deadline = Date.now() + 150000;
    while (true) {
      try {
        await status.filter({hasText:/proposal|confirmed|failed|error|cancelled|stopping/})
          .waitFor({state:'visible', timeout:9000});
        break;
      } catch (err) {
        const label = await status.innerText({timeout:1200});
        if (label.startsWith('{')) break;
        if (label !== 'waiting' || Date.now() >= deadline) throw err;
      }
    }
    const raw = await status.innerText({timeout:1200});
    if (!raw.startsWith('{')) throw Error('Relay stopped: ' + raw);
    const msg = JSON.parse(raw);
    const received = Date.now();
    const state = await guard();
    if (['confirmed','failed'].includes(msg.status)) return {msg, state};
    if (msg.status !== 'proposal' || id.endsWith('-N') || scrolled ||
        await status.innerText({timeout:1200}) !== raw || msg.id !== i ||
        !Number.isFinite(msg.at) || Math.abs(Date.now()/1000 - msg.at) > 2.5) throw Error('Invalid proposal');
    const started = Date.now();
    if (msg.action === 'CLICK' && i <= 4 && /^\d+ \d+$/.test(msg.args)) {
      const [x,y] = msg.args.split(' ').map(Number);
      if (x > 1000 || y > 1000) throw Error('Invalid point');
      await chrome.click([left + Math.round(x*(w-1)/1000), top + Math.round(y*(h-1)/1000)]);
    } else if (msg.action === 'SCROLL' && id.endsWith('-R') && i > 1 && ['UP','DOWN'].includes(msg.args)) {
      scrolled = true;
      await chrome.scroll([left + Math.floor(w/2), top + Math.floor(h/2)], msg.args.toLowerCase(), 1);
    } else throw Error('Outside scope');
    const completed = Date.now();
    await guard();
    const offsets = [received, started, completed, Date.now()].map(n => n - Math.round(msg.at*1000));
    await relay.playwright.getByRole('textbox', {name:'Driver timing'})
      .fill(JSON.stringify([i, ...offsets]), {timeout:1600});
    await send();
    if (!scrolled && i % 2 === 1) yield {posted:i};
  }
  throw Error('Missing terminal status');
}
