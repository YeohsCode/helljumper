// Run in the Codex built-in browser. Use a visible site and hidden receipt tab.
// These dimensions are the measured viewport and relative crop of this run.
async function runUnseen(hub, relay, visibility, id, path, allowedText = null, layout = [1527, 1235, 1, 1, 1510, 1228], parkPointer = false) {
  const [width, height, left, top, w, h] = layout;
  const status = relay.playwright.getByRole('status');
  async function guard() {
    const size = await hub.playwright.evaluate(() => [innerWidth, innerHeight]);
    if (!(await visibility.get()) || await hub.url() !== 'http://127.0.0.1:18523' + path ||
        await relay.url() !== 'http://127.0.0.1:18524/' || size[0] !== width || size[1] !== height ||
        left < 0 || top < 0 || w <= 0 || h <= 0 || left + w > width || top + h > height) {
      throw Error('Scene changed');
    }
  }
  await relay.reload();
  await relay.getAXState({emit: false});
  await hub.goto('about:blank');
  await hub.goto('http://127.0.0.1:18523' + path);
  await hub.getAXState({emit: false});
  await guard();
  if (await status.innerText({timeout: 2000}) !== id) throw Error('Check trial ID');
  for (let i = 1; i <= 5; i++) {
    await relay.playwright.getByRole('button', {name: 'Continue'}).click({timeout: 3000});
    await relay.getAXState({emit: false});
    for (let n = 0; n < 14; n++) {
      try {
        await status.filter({hasText: /proposal|confirmed|failed|error/})
          .waitFor({state: 'visible', timeout: 9000});
        break;
      } catch (e) {
        const label = await status.innerText({timeout: 1200});
        if (label.startsWith('{')) break;
        if (n === 13 || label !== 'waiting') throw e;
      }
    }
    const msg = JSON.parse(await status.innerText({timeout: 2000}));
    if (msg.status !== 'proposal') return msg;
    await guard();
    if (msg.id !== i || !Number.isFinite(msg.at) || Math.abs(Date.now() / 1000 - msg.at) > 2.5) {
      throw Error('Stale or duplicate proposal');
    }
    if (msg.action === 'CLICK') {
      const pt = msg.args.split(' ').map(Number);
      if (pt.length !== 2 || !pt.every(v => Number.isInteger(v) && v >= 0 && v <= 1000)) {
        throw Error('Invalid normalized point');
      }
      await hub.click([left + Math.round(pt[0] * (w - 1) / 1000), top + Math.round(pt[1] * (h - 1) / 1000)]);
      // An in-app pointer can obscure small controls. Only move on explicit opt-in.
      if (parkPointer) {
        const contentWidth = await hub.playwright.evaluate(() => document.documentElement.clientWidth);
        await hub.move([Math.min(contentWidth, width) - 3, 2]);
      }
    } else if (msg.action === 'TYPE' && allowedText && msg.args === allowedText) {
      await hub.typeText(null, allowedText);
    } else if (msg.action === 'SCROLL' && ['UP','DOWN'].includes(msg.args)) {
      await hub.scroll([Math.floor(width/2),Math.floor(height/2)],msg.args.toLowerCase(),1);
    } else {
      throw Error('Outside scope');
    }
    await hub.getAXState({emit: false});
  }
}
