// QA do Checkout + webhook REAIS no sandbox do Stripe (modo teste). Empresa fictícia, sem cobrança real.
// Pré-requisito: `bash preview/run-sandbox.sh` a correr e `stripe listen --forward-to .../api/billing/webhook` ativo.
// Uso: BASE=http://127.0.0.1:8001 node sandbox-checkout.js [start|pro|complete ...]   (por omissão: start)
// O navegador abre NA SUA MÁQUINA (headed). Na página do Stripe use o cartão de teste 4242 4242 4242 4242, data futura, CVC 123.
const { chromium } = require('playwright');
const BASE = process.env.BASE || 'http://127.0.0.1:8001';
const PLANS = process.argv.slice(2).length ? process.argv.slice(2) : ['start'];
const RUN = Date.now();
const res = [];
const ok = (n, c, x = '') => { res.push(c); console.log(`${c ? 'PASS' : 'FAIL'} ${n}${x ? ' — ' + x : ''}`); };
const A = async (m, p, b, t) => { const r = await fetch(BASE + '/api' + p, { method: m, headers: { 'Content-Type': 'application/json', ...(t ? { Authorization: 'Bearer ' + t } : {}) }, body: b ? JSON.stringify(b) : undefined }); let j = null; try { j = await r.json(); } catch {} return { s: r.status, b: j }; };
(async () => {
  const st = await fetch(BASE + '/__sandbox__/status').then((r) => r.json()).catch(() => null);
  if (!st || !st.sandbox) { console.error('A prévia não está em modo sandbox. Arranque com: bash preview/run-sandbox.sh'); process.exit(2); }
  console.log('Webhook local:', st.webhook_url_local, '· eventos aceites:', st.events_accepted.join(', '));
  const email = `sandbox.${RUN}@example.test`;
  const browser = await chromium.launch({ headless: false });
  const page = await (await browser.newContext({ viewport: { width: 1280, height: 900 } })).newPage();
  await page.goto(BASE + '/login'); await page.click('[data-testid=auth-tab-register]');
  await page.fill('[data-testid=register-name-input]', 'Responsável Fictício'); await page.fill('[data-testid=register-company-name-input]', 'Empresa Sandbox QA');
  await page.fill('[data-testid=register-email-input]', email); await page.fill('[data-testid=register-password-input]', 'SandboxQa-12345');
  await page.click('[data-testid=register-submit-button]'); await page.waitForURL(/planos/);
  const T = (await A('POST', '/auth/login', { email, password: 'SandboxQa-12345' })).b.access_token;
  const before = (await fetch(BASE + '/__sandbox__/status').then((r) => r.json())).stripe_payments;
  for (const plan of PLANS) {
    await page.goto(BASE + '/planos'); await page.waitForSelector('[data-testid=planos-page]');
    await page.click(`[data-testid=request-${plan}], [data-testid=renew-${plan}]`);
    await page.waitForURL(/checkout\.stripe\.com/, { timeout: 30000 });
    ok(`${plan}: redirecionado para o Checkout do Stripe (modo teste)`, /cs_test_/.test(page.url()), page.url().split('#')[0].slice(0, 70));
    console.log(`>>> Pague no navegador aberto (cartão 4242 4242 4242 4242). A aguardar a ativação via webhook (até 5 min)…`);
    await page.waitForURL(/checkout=success/, { timeout: 300000 });
    await page.waitForSelector(`[data-testid=current-${plan}]`, { timeout: 60000 }).then(() => ok(`${plan}: ativado automaticamente pelo webhook assinado`, true), () => ok(`${plan}: ativado automaticamente pelo webhook assinado`, false, 'verifique o `stripe listen` e o whsec'));
    const e = (await A('GET', '/billing/entitlements', null, T)).b;
    ok(`${plan}: direitos no servidor`, e.plan === plan && (plan === 'start' ? e.ai_modules_allowed.length === 0 : e.ai_modules_allowed.length === (plan === 'pro' ? 4 : 8)), `${e.plan} · ${e.ai_modules_allowed.length} módulos`);
    await page.screenshot({ path: `sandbox-${plan}.png` });
  }
  const s2 = await fetch(BASE + '/__sandbox__/status').then((r) => r.json());
  ok('pagamentos registados sem «needs_review»', s2.stripe_payments - before === PLANS.length && s2.needs_review === 0, JSON.stringify({ stripe_payments: s2.stripe_payments, needs_review: s2.needs_review }));
  console.log('Opcional (idempotência): `stripe events resend <evt_…>` e confirme que o plano não duplica; `stripe_payments` não aumenta.');
  await browser.close(); process.exit(res.every(Boolean) ? 0 : 1);
})().catch((e) => { console.error('ERRO', e.message.split('\n')[0]); process.exit(2); });
