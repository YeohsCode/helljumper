async function runTrial(hub, bridge, state, budgetMs = 40000) {
  const start = Date.now();
  const site = state.narrow === true ? 'http://127.0.0.1:18550/' : 'http://127.0.0.1:18523/';
  const port = state.port ?? 18524;
  const city = state.city ?? 'Paris';
  if (!Number.isInteger(port) || port < 18524 || port > 18549 ||
      !['Paris', 'Tokyo', 'New York', 'London'].includes(city)) {
    throw Error('Unknown trial');
  }
  const sink = 'http://127.0.0.1:' + port + '/';
  while (Date.now() - start < budgetMs) {
    if (await hub.url() !== site || await bridge.url() !== sink) throw Error('Page changed');
    const image = await hub.getScreenshot({emit: false});
    const payload = {image: Buffer.from(image).toString('base64'), receipt: state.id};
    await bridge.playwright.getByRole('textbox').fill(JSON.stringify(payload), {timeout: 3000});
    await bridge.playwright.getByRole('button', {name: 'Submit frame'}).click({timeout: 3000});
    await bridge.getAXState({emit: false});
    const status = bridge.playwright.getByRole('status');
    await status.filter({hasText: /observing|proposal|awaiting_review|failed|Error|loading/})
      .waitFor({state: 'visible', timeout: 4000});
    const res = JSON.parse(await status.innerText({timeout: 1000}));
    if (['observing', 'loading'].includes(res.status)) continue;
    nodeRepl.write(res);
    if (res.status !== 'proposal') return res.status;
    if (res.id !== state.id + 1 || await hub.url() !== site) throw Error('Context changed');
    if (res.action === 'CLICK' && [1, 3].includes(res.id)) {
      const point = res.args.split(' ').map(Number);
      if (point.length !== 2 || !point.every(v => Number.isInteger(v) && v >= 0 && v <= 1000)) {
        throw Error('Invalid normalized point');
      }
      await hub.click(point.map((v, i) => Math.round((res.size[i] - 1) * v / 1000)));
    } else if (res.action === 'TYPE' && res.id === 2 && res.args === city) {
      await hub.typeText(null, res.args);
    } else {
      throw Error('Outside authorized interaction');
    }
    await hub.getAXState({emit: false});
    state.id = res.id;
  }
  return 'continue_with_same_state';
}
