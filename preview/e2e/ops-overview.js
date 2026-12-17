// Painel «Operação e IA» do Super Admin na prévia local (dados fictícios, IA falsa, sem serviços externos).
// Uso: BASE=http://127.0.0.1:8012 node ops-overview.js
const { chromium } = require('playwright');
const BASE = process.env.BASE || 'http://127.0.0.1:8001';
let fails = 0; const ok = (n, c, x = '') => { if (!c) fails++; console.log(`${c ? 'PASS' : 'FAIL'} ${n}${x ? ' — ' + x : ''}`); };
const H = () => ({ 'x-forwarded-for': `10.${Math.floor(Math.random() * 250)}.${Math.floor(Math.random() * 250)}.${Math.floor(Math.random() * 250)}` });
const A = async (m, p, b, t) => { const r = await fetch(BASE + '/api' + p, { method: m, headers: { 'Content-Type': 'application/json', ...H(), ...(t ? { Authorization: 'Bearer ' + t } : {}) }, body: b ? JSON.stringify(b) : undefined }); let j = null; try { j = await r.json(); } catch {} return { s: r.status, b: j }; };
(async () => {
  const owner = (await A('POST', '/auth/login', { email: 'owner@example.test', password: 'preview-owner-pass-123' })).b.access_token;
  const before = (await A('GET', '/superadmin/ops-overview', null, owner)).b;
  const tag = Math.random().toString(36).slice(2, 8);
  const reg = (await A('POST', '/auth/register', { name: 'Resp Ficticio', email: `ops-${tag}@example.test`, password: 'segredo123', company_name: `Empresa Ficticia ${tag}` })).b;
  ok('utilizador comum não vê o painel (403)', (await A('GET', '/superadmin/ops-overview', null, reg.access_token)).s === 403);
  ok('sem sessão (401)', (await A('GET', '/superadmin/ops-overview')).s === 401);
  await A('PUT', `/superadmin/companies/${reg.company_id}/plan`, { plan: 'start' }, owner);
  await A('PUT', `/superadmin/companies/${reg.company_id}/plan`, { plan: 'complete', days: 30 }, owner);
  const call = await A('POST', '/price-lookup', { item_name: 'SEGREDO-PROMPT-XYZ' }, reg.access_token);
  ok('chamada de IA (falsa) autorizada no Complete', call.s === 200, String(call.s));
  const after = (await A('GET', '/superadmin/ops-overview', null, owner)).b;
  ok('Complete +1 e total +1, sem duplicar', after.accounts.by_plan.complete - before.accounts.by_plan.complete === 1 && after.accounts.total - before.accounts.total === 1);
  ok('consumo +1 com custo ESTIMADO (tarifa versionada) e rotulado', after.ai.real.total.calls - before.ai.real.total.calls === 1 && after.ai.real.ranking_by_feature.find((f) => f.feature === 'orcamentos_ia').calls_cost_estimated >= 1 && after.ai.tariff_version === 'tarifa-2026-12-v2');
  ok('sem conteúdo de prompt nem e-mail na resposta', !JSON.stringify(after).includes('SEGREDO-PROMPT-XYZ') && !JSON.stringify(after).includes(`ops-${tag}`));

  const browser = await chromium.launch();
  const p = await (await browser.newContext({ viewport: { width: 1280, height: 1000 } })).newPage();
  await p.goto(BASE + '/login'); await p.fill('[data-testid=login-email-input]', 'owner@example.test'); await p.fill('[data-testid=login-password-input]', 'preview-owner-pass-123');
  await p.click('[data-testid=login-submit-button]'); await p.waitForURL(/superadmin/);
  await p.click('[data-testid=tab-ops]'); await p.waitForSelector('[data-testid=ops-overview]');
  await p.waitForSelector('[data-testid=ops-models]');
  const num = async (t) => Number((await p.textContent(`[data-testid=${t}]`)).trim());
  ok('UI: contagens batem com a API', (await num('ops-total')) === after.accounts.total && (await num('ops-complete')) === after.accounts.by_plan.complete && (await num('ops-ai-total')) === after.ai.real.total.calls);
  ok('UI: rankings por modelo e funcionalidade visíveis', (await p.textContent('[data-testid=ops-models]')).includes('gpt-5.2') && (await p.textContent('[data-testid=ops-features]')).includes('orcamentos_ia'));
  ok('UI: custo mostrado em euros com a tarifa versionada (sem «0» inventado)', /€/.test(await p.textContent('[data-testid=ops-features]')) && (await p.textContent('[data-testid=ops-ai-note]')).includes('tarifa-2026-12-v2'));
  await p.screenshot({ path: process.env.SHOTS ? `${process.env.SHOTS}/ops-overview.png` : '/tmp/ops-overview.png', fullPage: true }).catch(() => {});
  await browser.close();
  console.log(fails ? `FALHAS: ${fails}` : 'Tudo OK'); process.exit(fails ? 1 : 0);
})();
