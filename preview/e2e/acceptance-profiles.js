// E2E de perfis de empresa (pintura e elétrica), desktop + iPhone emulado. Dados fictícios, prévia local.
// Uso: BASE=http://127.0.0.1:8012 SHOTS=/tmp/shots node acceptance-profiles.js pintura|eletrica   (precisa de pdftotext)
const { chromium, devices } = require('playwright');
const fs = require('fs');
const BASE = process.env.BASE || 'http://127.0.0.1:8001';
const DIR = process.env.SHOTS || '/tmp/domus-profiles'; fs.mkdirSync(DIR + '/shots', { recursive: true });
const log = [];
const ok = (sec, name, cond, extra = '') => { log.push({ sec, name, pass: !!cond, extra }); console.log(`${cond ? 'PASS' : 'FAIL'} [${sec}] ${name}${extra ? ' — ' + extra : ''}`); };
const { execSync } = require('child_process');
const KIND = process.argv[2]; // pintura | eletrica
const RUN = Date.now();
const CFG = {
  pintura: { name: 'Pinturas Horizonte QA', email: `qa.pintura.${RUN}@example.test`, act: 'pintura', client: 'Maria Fictícia Silva' },
  eletrica: { name: 'Eletricidade Aurora QA', email: `qa.eletrica.${RUN}@example.test`, act: 'eletricidade', client: 'João Fictício Costa' },
}[KIND];
const A = async (m, path, body, t) => { const r = await fetch(BASE + '/api' + path, { method: m, headers: { 'Content-Type': 'application/json', ...(t ? { Authorization: 'Bearer ' + t } : {}) }, body: body ? JSON.stringify(body) : undefined }); let b = null; try { b = await r.json(); } catch {} return { s: r.status, b }; };
const sec = (s) => `${KIND}/${s}`;
const pdfText = (f) => execSync(`pdftotext -layout ${f} -`).toString();
(async () => {
  const br = await chromium.launch();
  let ctx = await br.newContext({ viewport: { width: 1440, height: 1000 }, acceptDownloads: true }); let p = await ctx.newPage();
  const errs = []; p.on('pageerror', e => errs.push(e.message));
  const shot = (n, pg = p) => pg.screenshot({ path: `${DIR}/shots/${KIND}-${n}.png` });
  // registo
  await p.goto(BASE + '/login'); await p.click('[data-testid=auth-tab-register]');
  await p.fill('[data-testid=register-name-input]', 'Diego Teste QA'); await p.fill('[data-testid=register-company-name-input]', CFG.name);
  await p.fill('[data-testid=register-email-input]', CFG.email); await p.fill('[data-testid=register-password-input]', 'QaTeste-12345');
  await p.click(`[data-testid=activity-btn-${CFG.act}]`); await shot('01-registo'); await p.click('[data-testid=register-submit-button]');
  await p.waitForURL(/planos/, { timeout: 20000 });
  await p.click('[data-testid=request-start]'); await p.waitForURL(/__preview__\/checkout\//); await p.click('[data-testid=fake-pay]'); await p.waitForSelector('[data-testid=current-start]', { timeout: 30000 });
  await p.goto(BASE + '/'); await p.waitForSelector('[data-testid=dashboard-page]'); await p.waitForTimeout(1200); await shot('02-dashboard');
  const badge = (await p.textContent('[data-testid=sidebar-industry-badges]')).trim();
  ok(sec('registo'), `atividade «${CFG.act}» refletida no selo da empresa`, KIND === 'pintura' ? /pintura/i.test(badge) : /eletricidade/i.test(badge), badge);
  ok(sec('menu'), 'Painel Master (SaaS) não aparece a empresa normal', !(await p.isVisible('[data-testid=nav-superadmin]').catch(() => false)));
  ok(sec('menu'), KIND === 'pintura' ? 'Legenda de Quadro/Máscara DIN (elétricos) ocultos' : 'Legenda de Quadro/Máscara DIN visíveis', KIND === 'pintura' ? !(await p.isVisible('[data-testid=nav-legenda-quadro]')) : await p.isVisible('[data-testid=nav-legenda-quadro]'));
  const T = (await A('POST', '/auth/login', { email: CFG.email, password: 'QaTeste-12345' })).b.access_token;
  // contactos reais (fictícios) da empresa
  const ss = await A('GET', '/system-settings', null, T); const ci = { ...(ss.b.company_info || {}), phone: '+351 910 000 111', email: 'geral@' + (KIND === 'pintura' ? 'horizonte' : 'aurora') + '.example.test' };
  await A('PUT', '/system-settings', { company_info: ci }, T);
  // orçamento
  await p.goto(BASE + '/orcamentos'); await p.click('[data-testid=new-budget-btn]');
  await p.fill('[data-testid=budget-title-input]', KIND === 'pintura' ? 'Orçamento Pintura Moradia' : 'Orçamento Instalação Elétrica'); await p.fill('[data-testid=budget-client-input]', CFG.client); await p.fill('[data-testid=budget-phone-input]', '910000222');
  const cats = await p.$$eval('[data-testid=item-category-0] option', o => o.map(x => x.textContent));
  const hasElec = cats.some(c => /Quadros & Prote|Cabos & Condutores/.test(c));
  ok(sec('catálogo'), KIND === 'pintura' ? 'categorias sem catálogo elétrico (só pintura)' : 'categorias elétricas mantidas', KIND === 'pintura' ? !hasElec && cats.some(c => /Tintas/.test(c)) : hasElec, cats.slice(1, 6).join(' | '));
  const plan = KIND === 'pintura' ? [['Tintas & Primários', 1, 6, 38, 0.4], ['Mão de Obra – Pintura', 1, 120, 6.5, 0.6]] : [['Cabos & Condutores', 1, 50, 1.2, 0.5], ['Mao de Obra - Eletricista', 1, 8, 18, 0.6]];
  for (let i = 0; i < plan.length; i++) {
    if (i > 0) await p.click('[data-testid=add-item-btn]');
    const [cat, ni, q, c, m] = plan[i];
    await p.selectOption(`[data-testid=item-category-${i}]`, { label: cat });
    await p.selectOption(`[data-testid=item-name-${i}]`, { index: ni });
    await p.fill(`[data-testid=item-qty-${i}]`, String(q)); const qty = p.locator(`[data-testid=item-qty-${i}]`);
    await qty.locator('xpath=following::input[@type="number"][1]').fill(String(c)); await qty.locator('xpath=following::input[@type="number"][2]').fill(String(m));
  }
  const u0 = await p.inputValue('[data-testid=item-unit-0]'), u1 = await p.inputValue('[data-testid=item-unit-1]');
  const k0 = await p.inputValue('[data-testid=item-kind-0]'), k1 = await p.inputValue('[data-testid=item-kind-1]');
  ok(sec('unidades'), 'unidade vem do catálogo (material) e da linha de mão de obra', KIND === 'pintura' ? (u0 === 'un' && u1 === 'm²') : (u0 === 'm' && u1.length > 0), `u0=${u0} u1=${u1}`);
  ok(sec('tipo'), 'linha de mão de obra marcada «mão de obra», material «material»', k0 === 'material' && k1 === 'mao_de_obra', `k0=${k0} k1=${k1}`);
  await p.click('[data-testid=pay-method-transfer-ncia-bancaria]'); await p.click('[data-testid=pay-split-30-no-in-ci]'); await shot('03-orcamento-form');
  await p.click('[data-testid=save-budget-btn]'); await p.waitForTimeout(1800);
  const bl = (await A('GET', '/budgets', null, T)).b; const bud = bl[0];
  ok(sec('orçamento'), 'guardado com unit/kind por linha', bud && bud.items.length === 2 && bud.items[1].kind === 'mao_de_obra' && bud.items[0].kind === 'material' && !!bud.items[1].unit, JSON.stringify(bud.items.map(i => [i.unit, i.kind])));
  // propostas + PDF
  await p.click('[data-testid^=generate-proposals-]'); await p.waitForTimeout(2000);
  const props = (await A('GET', '/proposals', null, T)).b;
  const desc = props[0].description; const electric = /elétricos e de telecomunicações/.test(desc);
  ok(sec('proposta'), KIND === 'pintura' ? 'texto da proposta neutro (sem «elétricos»)' : 'texto da proposta elétrico mantido', KIND === 'pintura' ? !electric : electric, desc.slice(0, 60));
  await p.goto(BASE + '/propostas'); await p.waitForTimeout(1500); await shot('04-propostas');
  let [dl] = await Promise.all([p.waitForEvent('download', { timeout: 30000 }), p.locator('[data-testid^=export-pdf-]').nth(2).click()]); const f1 = `${DIR}/${KIND}-proposta.pdf`; await dl.saveAs(f1);
  const t1 = pdfText(f1);
  ok(sec('PDF proposta'), 'cabeçalho com o nome real da empresa', t1.includes(CFG.name.toUpperCase()), CFG.name);
  ok(sec('PDF proposta'), 'sem «DOMOS»/Obelisco e sem contactos de terceiros', !/DOMOS|obelisco|911 ?132 ?401|911 ?324 ?011/i.test(t1));
  ok(sec('PDF proposta'), 'contactos próprios (fictícios) aparecem', /910 000 111/.test(t1));
  ok(sec('PDF proposta'), 'unidade na quantidade (m²/m)', KIND === 'pintura' ? /120 m²/.test(t1) : /50 m\b/.test(t1), (t1.match(/\d+ (m²|m|un)\b/g) || []).join(','));
  ok(sec('PDF proposta'), 'sem «Grande Lisboa» imposto', !/Grande Lisboa/.test(t1));
  if (KIND === 'eletrica') ok(sec('PDF proposta'), 'subtítulo histórico elétrico mantido', /INSTALAÇÕES & SERVIÇOS/.test(t1));
  await p.goto(BASE + '/orcamentos'); await p.waitForTimeout(1500);
  [dl] = await Promise.all([p.waitForEvent('download', { timeout: 30000 }), p.locator('[data-testid^=checklist-pdf-]').first().click()]); const f2 = `${DIR}/${KIND}-checklist.pdf`; await dl.saveAs(f2);
  const t2 = pdfText(f2);
  ok(sec('PDF checklist'), 'só material: mão de obra fora da checklist', KIND === 'pintura' ? !/Pintura de paredes|Mão de Obra/i.test(t2) && /Tinta/i.test(t2) : !/Eletricista|M[ãa]o de obra/i.test(t2.replace(/RESPONS/g, '')) && /Cabo/i.test(t2), '');
  ok(sec('PDF checklist'), 'unidade correta e sem branding/contactos de terceiros', (KIND === 'pintura' ? /\bUN\b/.test(t2) : /\bm\b/i.test(t2)) && !/obelisco|DOMOS|911 ?132|instagram/i.test(t2));
  ok(sec('PDF checklist'), 'cabeçalho com o nome da empresa', t2.toUpperCase().includes(CFG.name.toUpperCase()));
  // agenda: sem aviso Google Calendar
  const emp = await A('POST', '/payroll/employees', { name: 'Técnico Fictício', email: 't.' + KIND + '@example.test', role: 'Técnico', category: 'Oficial', contract_type: 'sem_termo', admission_date: '2026-01-10', base_salary: 1000, hourly_rate: 6, meal_allowance: 6 }, T);
  await p.goto(BASE + '/agenda'); await p.click('[data-testid=new-appointment-btn]'); await p.fill('[data-testid=appointment-title-input]', 'Visita de medição');
  const dlg = p.locator('[role=dialog]'); await dlg.locator('input[type=date]').fill('2026-12-22'); await p.fill('[data-testid=appointment-start-time]', '09:00'); await p.fill('[data-testid=appointment-end-time]', '10:00'); await dlg.locator('text=Técnico Fictício').first().click();
  await p.click('[data-testid=save-appointment-btn]'); await p.waitForTimeout(700);
  const toast = await p.textContent('[data-sonner-toaster]').catch(() => ''); ok(sec('agenda'), 'aviso sem «Google Calendar» quando não há integração', /Agendamento criado/.test(toast) && !/Google Calendar/.test(toast), toast.trim());
  await shot('05-agenda-toast');
  // despesa desktop
  await p.goto(BASE + '/despesas'); await p.click('[data-testid=new-expense-btn]'); await p.fill('[data-testid=exp-date]', '2026-12-15'); await p.fill('[data-testid=exp-supplier]', 'Fornecedor Fictício'); await p.fill('[data-testid=exp-gross]', '123'); await p.click('[data-testid=save-expense-btn]'); await p.waitForTimeout(1200);
  ok(sec('despesa'), 'despesa manual (desktop)', (await A('GET', '/expenses', null, T)).b.length === 1);
  // ===== MÓVEL =====
  const st = await ctx.storageState(); await ctx.close();
  ctx = await br.newContext({ ...devices['iPhone 13'], storageState: st, acceptDownloads: true }); p = await ctx.newPage(); p.on('pageerror', e => errs.push('m:' + e.message));
  for (const [r, n] of [['/', 'dashboard'], ['/orcamentos', 'orcamentos'], ['/propostas', 'propostas'], ['/despesas', 'despesas'], ['/obras', 'obras'], ['/agenda', 'agenda'], ['/faturas', 'faturas'], ['/planos', 'planos']]) {
    await p.goto(BASE + r); await p.waitForTimeout(1500);
    const ov = await p.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth); const vw = await p.evaluate(() => window.innerWidth);
    ok(sec('móvel'), `${r} sem scroll horizontal (vw=${vw})`, ov <= 1 && vw <= 400, 'overflow=' + ov); await shot('m-' + n);
  }
  for (const [r, id] of [['/orcamentos', 'new-budget-btn'], ['/despesas', 'new-expense-btn']]) {
    await p.goto(BASE + r); await p.waitForTimeout(1200); const bb = await p.locator(`[data-testid=${id}]`).boundingBox();
    ok(sec('móvel'), `botão ${id} totalmente visível e clicável`, bb && bb.x >= 0 && bb.x + bb.width <= 391, bb && `x=${Math.round(bb.x)} w=${Math.round(bb.width)}`);
  }
  // formulário de orçamento no telemóvel: abrir (clique real), preencher e guardar
  await p.goto(BASE + '/orcamentos'); await p.click('[data-testid=new-budget-btn]'); await p.waitForTimeout(800);
  const dov = await p.evaluate(() => { const d = document.querySelector('[role=dialog]'); const r = d.getBoundingClientRect(); return { l: r.left, r: r.right, vw: window.innerWidth, sw: d.scrollWidth - d.clientWidth }; });
  ok(sec('móvel'), 'formulário de orçamento cabe no ecrã (sem corte à direita)', dov.l >= -1 && dov.r <= dov.vw + 1 && dov.sw <= 1, JSON.stringify(dov)); await shot('m-orcamento-form-topo');
  await p.fill('[data-testid=budget-title-input]', 'Orçamento móvel'); await p.fill('[data-testid=budget-client-input]', 'Cliente Móvel Fictício');
  await p.fill('[data-testid=item-name-input-0]', 'Item livre móvel'); await p.fill('[data-testid=item-qty-0]', '2'); await p.locator('[data-testid=item-qty-0]').locator('xpath=following::input[@type="number"][1]').fill('10');
  await p.locator('[data-testid=item-unit-0]').scrollIntoViewIfNeeded(); await shot('m-orcamento-form-itens');
  await p.click('[data-testid=pay-method-numerario]'); await p.click('[data-testid=pay-split-100-na-conc]'); await p.locator('[data-testid=save-budget-btn]').scrollIntoViewIfNeeded(); await shot('m-orcamento-form-fim');
  const sb = await p.locator('[data-testid=save-budget-btn]').boundingBox(); ok(sec('móvel'), 'botão «Guardar Orçamento» visível dentro do ecrã', sb && sb.x >= 0 && sb.x + sb.width <= 391, sb && `x=${Math.round(sb.x)} w=${Math.round(sb.width)}`);
  await p.click('[data-testid=save-budget-btn]'); await p.waitForTimeout(1500);
  ok(sec('móvel'), 'orçamento criado a partir do telemóvel', (await A('GET', '/budgets', null, T)).b.length === 2);
  // despesa no telemóvel
  await p.goto(BASE + '/despesas'); await p.click('[data-testid=new-expense-btn]'); await p.waitForTimeout(700);
  const eo = await p.evaluate(() => { const d = document.querySelector('[role=dialog]'); const r = d.getBoundingClientRect(); return { l: r.left, r: r.right, vw: window.innerWidth, sw: d.scrollWidth - d.clientWidth }; });
  ok(sec('móvel'), 'formulário de despesa cabe no ecrã', eo.l >= -1 && eo.r <= eo.vw + 1 && eo.sw <= 1, JSON.stringify(eo)); await shot('m-despesa-form');
  await p.fill('[data-testid=exp-date]', '2026-12-16'); await p.fill('[data-testid=exp-supplier]', 'Fornecedor Móvel'); await p.fill('[data-testid=exp-gross]', '50'); await p.click('[data-testid=save-expense-btn]'); await p.waitForTimeout(1200);
  ok(sec('móvel'), 'despesa criada a partir do telemóvel', (await A('GET', '/expenses', null, T)).b.length === 2);
  // propostas móvel: botões de ação visíveis
  await p.goto(BASE + '/propostas'); await p.waitForTimeout(1500); const sbtn = await p.locator('[data-testid=settings-btn]').boundingBox(); ok(sec('móvel'), 'botão «Pagamento e Condições» visível', sbtn && sbtn.x >= 0 && sbtn.x + sbtn.width <= 391);
  ok(sec('geral'), 'sem erros de página', errs.length === 0, errs.slice(0, 2).join('|'));
  fs.writeFileSync(`${DIR}/result-${KIND}.json`, JSON.stringify(log, null, 2));
  await br.close();
  const failed = log.filter((x) => !x.pass).length; console.log(`TOTAL ${log.length} · FAIL ${failed}`); process.exit(failed ? 1 : 0);
})().catch(e => { console.error('ERRO', e.message.split('\n')[0]); process.exit(2); });
