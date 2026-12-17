// Demonstração = experiência Complete (prévia local, fornecedor de IA FALSO: nada é chamado ao vivo). Uso: BASE=http://127.0.0.1:8012 node demo-completa.js
const { chromium } = require('playwright');
const fs = require('fs');
const BASE = process.env.BASE || 'http://127.0.0.1:8001';
let fails = 0; const ok = (n, c, x = '') => { if (!c) fails++; console.log(`${c ? 'PASS' : 'FAIL'} ${n}${x ? ' — ' + x : ''}`); };
const H = () => ({ 'x-forwarded-for': `10.${Math.floor(Math.random() * 250)}.${Math.floor(Math.random() * 250)}.${Math.floor(Math.random() * 250)}` });
const A = async (m, p, b, t) => { const isF = b instanceof FormData; const r = await fetch(BASE + '/api' + p, { method: m, headers: { ...(isF ? {} : { 'Content-Type': 'application/json' }), ...H(), ...(t ? { Authorization: 'Bearer ' + t } : {}) }, body: b ? (isF ? b : JSON.stringify(b)) : undefined }); let j = null; try { j = await r.json(); } catch {} return { s: r.status, b: j }; };
const png = () => { const f = new FormData(); f.append('file', new Blob([Buffer.from('89504e470d0a1a0a' + '00'.repeat(64), 'hex')], { type: 'image/png' }), 'f.png'); return f; };
const pdf = (n = 'e.pdf') => { const f = new FormData(); f.append('file', new Blob([Buffer.from('%PDF-1.4\n' + '0'.repeat(64))], { type: 'application/pdf' }), n); return f; };
const AI = {
  contabilista_ia: (t) => A('POST', '/contabilista/chat', { session_id: 's1', message: 'Qual a taxa de IVA?' }, t),
  despesas_ia: (t) => A('POST', '/expenses/extract', png(), t), faturas_ia: (t) => A('POST', '/invoices/extract', png(), t),
  orcamentos_ia: (t) => A('POST', '/price-lookup', { item_name: 'Cabo 3x2.5' }, t), cfo_ia: (t) => A('POST', '/cfo-virtual/analyze', { foco_extra: '' }, t),
  analise_bancaria_ia: (t) => A('POST', '/bank-analysis/upload', pdf(), t), importacao_propostas_ia: (t) => A('POST', '/proposal-import/extract', pdf('p.pdf'), t),
  importacao_faturas_stock_ia: (t) => A('POST', '/materials/import-invoice/extract', png(), t),
};
(async () => {
  const owner = (await A('POST', '/auth/login', { email: 'owner@example.test', password: 'preview-owner-pass-123' })).b.access_token;
  const demo = (await A('POST', '/superadmin/demos', { ai_real: true }, owner)).b;
  ok('demo criada com a opção «IA real» (permitida pela configuração da prévia)', demo && demo.ai_real === true);
  const T = (await A('POST', '/auth/login', { email: demo.email, password: demo.password })).b.access_token;
  const res = {}; const detail = {};
  for (const k of ['contabilista_ia', 'despesas_ia', 'faturas_ia', 'orcamentos_ia', 'analise_bancaria_ia', 'importacao_propostas_ia', 'cfo_ia', 'importacao_faturas_stock_ia']) { const r = await AI[k](T); res[k] = r.s; detail[k] = r.b && r.b.detail; }
  ok('6 módulos chegam ao fornecedor (falso), incluindo orçamentos (gpt-5.2) com tarifa oficial', ['contabilista_ia', 'despesas_ia', 'faturas_ia', 'orcamentos_ia', 'analise_bancaria_ia', 'importacao_propostas_ia'].every((k) => res[k] === 200), JSON.stringify(res));
  ok('CFO (gpt-5.4) autorizado e reservado; sem extrato falha com 400 claro (demo vazia)', res.cfo_ia === 400 && /extrato/.test(detail.cfo_ia));
  ok('teto de custo: a chamada seguinte recusa com 429 «Limite de IA» (reserva do pior caso ≤ 1 €)', res.importacao_faturas_stock_ia === 429 && /Limite/.test(detail.importacao_faturas_stock_ia));
  ok('ficheiro acima do limite (1 MB) recusado com 413', await (async () => { const f = new FormData(); f.append('file', new Blob([Buffer.concat([Buffer.from('89504e47', 'hex'), Buffer.alloc(1_100_000)])], { type: 'image/png' }), 'g.png'); return (await A('POST', '/expenses/extract', f, T)).s === 413; })());
  const mine = (await A('GET', '/superadmin/demos', null, owner)).b.demos.find((d) => d.demo_id === demo.demo_id);
  ok('reserva por demo visível (chamadas e custo de pior caso, nunca acima de 1 €)', mine && mine.ai_calls === 7 && mine.ai_cost_est_eur > 0.8 && mine.ai_cost_est_eur <= 1, JSON.stringify([mine.ai_calls, mine.ai_cost_est_eur]));

  // fluxos completos + PDF no navegador
  let r = await A('POST', '/budgets', { title: 'Orçamento Demo', client_name: 'Cliente Fictício', client_phone: '910000000', items: [{ category: 'Cabos', name: 'Cabo 3x2.5', unit: 'm', quantity: 20, unit_cost: 1.5, margin: 0.6 }] }, T);
  ok('orçamento criado na empresa da demo', r.s === 200); const bid = r.b.id;
  ok('propostas geradas', (await A('POST', `/budgets/${bid}/generate-proposals`, {}, T)).s === 200);
  const props = (await A('GET', '/proposals', null, T)).b; const pid = (Array.isArray(props) ? props : props.proposals)[0].id;
  ok('agenda e pedido de serviço', (await A('POST', '/appointments', { title: 'Visita', client_name: 'Cliente Fictício', date: '2026-12-20', time_start: '09:00', time_end: '10:00' }, T)).s === 200
    && [200, 201].includes((await A('POST', '/service-orders', { client_name: 'Cliente Fictício', email: 'c@exemplo.com', phone: '910000000', address: 'Rua Fictícia 1', description: 'Avaria', service_type: 'eletricidade' }, T)).s));

  const browser = await chromium.launch();
  const p = await (await browser.newContext({ viewport: { width: 1280, height: 1000 }, acceptDownloads: true })).newPage();
  await p.goto(BASE + '/login'); await p.fill('[data-testid=login-email-input]', demo.email); await p.fill('[data-testid=login-password-input]', demo.password);
  await p.click('[data-testid=login-submit-button]'); await p.waitForSelector('[data-testid=demo-banner]', { timeout: 20000 });
  await p.goto(BASE + '/propostas'); await p.waitForTimeout(1500);
  const btn = p.locator(`[data-testid="export-pdf-${pid}"]`); let good = false;
  if (await btn.count()) { const [dl] = await Promise.all([p.waitForEvent('download', { timeout: 20000 }).catch(() => null), btn.first().click()]); if (dl) { const f = await dl.path(); good = fs.statSync(f).size > 2000 && fs.readFileSync(f).slice(0, 4).toString() === '%PDF'; } }
  ok('PDF da proposta gerado na demo (válido)', good);
  // tutorial de adesão na página Planos (vendas abertas na prévia e simulação de vendas fechadas)
  await p.goto(BASE + '/planos'); await p.waitForSelector('[data-testid=demo-tutorial]', { timeout: 20000 });
  const exp = (await p.textContent('[data-testid=demo-expiry]')).replace(/\s+/g, ' ');
  const when = new Date(demo.expires_at);
  ok('tutorial: data/hora real de expiração legível e aviso de que a conta e os dados serão apagados', /serão apagados/.test(exp) && exp.includes(String(when.getUTCFullYear())) && exp.includes(when.toISOString().slice(0, 16).replace('T', ' ')), exp.slice(0, 140));
  const steps = await p.$$eval('[data-testid^="demo-step-"]', (e) => e.map((x) => x.textContent));
  ok('tutorial: 4 passos (conta com dados reais, empresa, Start, Pro/Complete opcional)', steps.length === 4 && /e-mail e dados reais/.test(steps[0]) && /própria empresa/.test(steps[1]) && /Start/.test(steps[2]) && /Pro \(4 módulos de IA\) ou o Complete \(8 módulos de IA\)/.test(steps[3]));
  ok('vendas abertas: nota de pagamento só depois de escolher o plano', /pagamento é feito/.test(await p.textContent('[data-testid=demo-sales-note]')));
  await p.route('**/api/billing/plans', async (route) => { const resp = await route.fetch(); const j = await resp.json(); j.online_payments_enabled = false; await route.fulfill({ response: resp, json: j }); });
  await p.reload(); await p.waitForSelector('[data-testid=demo-sales-note]');
  const note = await p.textContent('[data-testid=demo-sales-note]');
  ok('vendas fechadas: não promete pagamento já', /vendas online estão fechadas/.test(note) && /ainda não é possível pagar/.test(note));
  ok('CTA «Criar conta para aderir» presente', (await p.textContent('[data-testid=demo-create-account]')).includes('Criar conta para aderir'));
  await p.screenshot({ path: process.env.SHOTS ? `${process.env.SHOTS}/demo-tutorial.png` : '/tmp/demo-tutorial.png', fullPage: true }).catch(() => {});
  await browser.close();
  console.log(fails ? `FALHAS: ${fails}` : 'Tudo OK'); process.exit(fails ? 1 : 0);
})();
