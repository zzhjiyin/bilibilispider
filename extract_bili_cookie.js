// Read bilibili cookies from a Chrome instance started with --remote-debugging-port=9333
// and write them to .env as BILI_COOKIE. Does not print cookie values.
const fs = require('fs');
const path = require('path');

const PORT = 9333;
const ENV_PATH = path.join(__dirname, '.env');

async function main() {
  const targets = await (await fetch(`http://127.0.0.1:${PORT}/json`)).json();
  const page = targets.find(t => t.type === 'page');
  if (!page) throw new Error('No page target found');
  const ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
  const cookies = await new Promise((res, rej) => {
    ws.onmessage = ev => {
      const msg = JSON.parse(ev.data);
      if (msg.id === 1) msg.error ? rej(new Error(msg.error.message)) : res(msg.result.cookies);
    };
    ws.send(JSON.stringify({ id: 1, method: 'Network.getCookies', params: { urls: ['https://www.bilibili.com/', 'https://api.bilibili.com/', 'https://space.bilibili.com/'] } }));
  });
  ws.close();

  const map = new Map();
  for (const c of cookies) if (c.domain.endsWith('bilibili.com')) map.set(c.name, c.value);
  const required = ['SESSDATA', 'bili_jct', 'buvid3', 'DedeUserID'];
  const missing = required.filter(k => !map.has(k));
  if (missing.length) {
    console.log('NOT_LOGGED_IN missing: ' + missing.join(', '));
    process.exit(2);
  }
  const cookieStr = [...map].map(([k, v]) => `${k}=${v}`).join('; ');

  let env = fs.existsSync(ENV_PATH) ? fs.readFileSync(ENV_PATH, 'utf8') : '';
  const line = `BILI_COOKIE=${cookieStr}`;
  env = /^BILI_COOKIE=.*$/m.test(env) ? env.replace(/^BILI_COOKIE=.*$/m, () => line) : (env && !env.endsWith('\n') ? env + '\n' : env) + line + '\n';
  fs.writeFileSync(ENV_PATH, env, 'utf8');
  console.log(`OK wrote ${map.size} cookies (${[...map.keys()].join(', ')}) to ${ENV_PATH}`);
}

main().catch(e => { console.error('ERROR ' + e.message); process.exit(1); });
