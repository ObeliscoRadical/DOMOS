// Regressão: "Dashboard em branco após cadastro/login".
// Uso: BASE=http://127.0.0.1:8001 PLAN=start node regression-dashboard.js
//   PLAN = nome do plano a ativar via Super Admin (candidato: start; produção 6dc9cb9: starter)
// Falha (exit 1) se o Dashboard não renderizar ou se houver exceção de página.
const { chromium } = require('playwright');
const BASE = process.env.BASE || 'http://127.0.0.1:8001';
const PLAN = process.env.PLAN || 'start';
const OUT = process.env.OUT || '';
const AS_OWNER = process.env.AS_OWNER === '1';   // entra com a conta da empresa-base em vez de uma conta registada
const j = async (p, o = {}) => {
  const r = await fetch(BASE + '/api' + p, { ...o, headers: { 'Content-Type': 'application/json', ...(o.headers || {}) }, body: o.body ? JSON.stringify(o.body) : undefined });
  let b = null; try { b = await r.json(); } catch {}
  return { s: r.status, b };
};
(async () => {
  const owner = await j('/auth/login', { method: 'POST', body: { email: 'owner@example.test', password: 'preview-owner-pass-123' } });
  const OWN = { Authorization: 'Bearer ' + owner.b.access_token };
  const email = `reg-${Date.now()}@example.test`;
  const reg = await j('/auth/register', { method: 'POST', body: { name: 'Resp Fictício', email, password: 'segredo123', company_name: 'Empresa Fictícia Regressão' } });
  const act = await j(`/superadmin/companies/${reg.b.company_id}/plan`, { method: 'PUT', headers: OWN, body: { plan: PLAN } });
  if (act.s !== 200) { console.log('FAIL ativação', act.s, JSON.stringify(act.b)); process.exit(2); }

  const browser = await chromium.launch();
  const page = await (await browser.newContext({ viewport: { width: 1440, height: 1000 } })).newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.goto(BASE + '/login');
  await page.fill('[data-testid=login-email-input]', AS_OWNER ? 'owner@example.test' : email);
  await page.fill('[data-testid=login-password-input]', AS_OWNER ? 'preview-owner-pass-123' : 'segredo123');
  await page.click('[data-testid=login-submit-button]');
  await page.waitForTimeout(3000);
  if (AS_OWNER) { await page.goto(BASE + '/'); }   // Super Admin tem acesso irrestrito: abre o Dashboard
  await page.waitForTimeout(3000);
  const url = page.url();
  const dash = await page.isVisible('[data-testid=dashboard-page]').catch(() => false);
  const bodyText = (await page.evaluate(() => document.body.innerText)).trim();
  if (OUT) await page.screenshot({ path: OUT });
  console.log(JSON.stringify({ url, dashboardVisible: dash, bodyChars: bodyText.length, pageErrors: errors }));
  await browser.close();
  const ok = dash && bodyText.length > 200 && errors.length === 0;
  console.log(ok ? 'PASS: Dashboard renderizou' : 'FAIL: Dashboard em branco / com erro');
  process.exit(ok ? 0 : 1);
})();
