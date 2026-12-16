// Ajustes no Balcão feitos direto no GitHub (sem passar pelo PC / publicar.py).
// Abre public/balcao.enc com a chave das TVs, aplica os AJUSTES abaixo e fecha de novo.
//
//   CHAVE_TV=... node ferramentas/ajustar_balcao.js public/balcao.enc
//
// AJUSTES:
//   remover": ["chave", ...]  → tira o consultor do Balcão (botão de entrar e links dele em todas as unidades)
//   links: {"idUnidade": {"chave": "código da página no EVO"}}  → troca/acrescenta o link de um consultor numa unidade
// Só guarda o primeiro nome (chave) e o código da página de vendas, que já é público. Nada de senha nem venda.
const crypto = require('crypto'), fs = require('fs');

const arq = process.argv[2];
const k = Buffer.from(process.env.CHAVE_TV || '', 'base64url');
if (k.length !== 32) { console.log('ajustar_balcao: sem CHAVE_TV, nada feito'); process.exit(0); }
const aj = {
  remover: ['matheus', 'leticia', 'alana', 'ana', 'renato'],   // saíram do time (14/12/2026; renato 15/12)
  links: {},
};

const buf = fs.readFileSync(arq);
const d = crypto.createDecipheriv('aes-256-gcm', k, buf.subarray(0, 12));
d.setAuthTag(buf.subarray(buf.length - 16));
const B = JSON.parse(Buffer.concat([d.update(buf.subarray(12, buf.length - 16)), d.final()]).toString('utf8'));

const sai = new Set(aj.remover || []);
const antes = (B.operadores || []).length;
B.operadores = (B.operadores || []).filter(o => !sai.has(o.chave));
let tirados = 0, trocados = 0;
for (const u of B.unidades || []) {
  u.paginas = u.paginas || {};
  for (const c of sai) if (u.paginas[c]) { delete u.paginas[c]; tirados++; }
  const novos = (aj.links || {})[String(u.idBranch)] || {};
  for (const [c, cod] of Object.entries(novos)) if (!sai.has(c) && u.paginas[c] !== cod) { u.paginas[c] = cod; trocados++; }
}

// ---- links: apaga todos e coloca os do EVO (15/12/2026) ----------------------------------------------------------
// ferramentas/balcao-links-evo.txt = página CALLCENTER de cada consultor em cada unidade, lida no EVO
// (Administrativo › Página de vendas). Formato: unidade:natalia,marcus,felipe;...  Marcus: "CALLCENTER - MARCUS".
const ORDEM = ['natalia', 'marcus', 'felipe'];
const LINKS_EVO = {};
for (const parte of fs.readFileSync(require('path').join(__dirname, 'balcao-links-evo.txt'), 'utf8').trim().split(';')) {
  const [id, lista] = parte.split(':');
  LINKS_EVO[id] = Object.fromEntries(lista.split(',').map((c, i) => [ORDEM[i], c]).filter(([, c]) => c));
}
let nLinks = 0;
for (const u of B.unidades || []) { u.paginas = Object.assign({}, LINKS_EVO[String(u.idBranch)] || {}); nLinks += Object.keys(u.paginas).length; }
console.log(`Balcão: links antigos apagados, ${nLinks} links do EVO (Natalia, Marcus, Felipe)`);

// ---- planos exatamente como no site do EVO (15/12/2026) --------------------------------------------------------
// SITE: os planos que o site do EVO de cada unidade oferece, na ordem do site (lidos em 15/12/2026 nas páginas
// CALLCENTER). Cada item: [nome no EVO, 'm' = mensal ou nº de parcelas, valor de referência (total ou mensal)].
// A cada publicação o contrato (código), preço, matrícula e promoção vêm do EVO (coletor/balcao_evo.py): o nome acha
// o contrato; o valor de referência só desempata quando há dois contratos com o mesmo nome. Vouchers: só os válidos
// no EVO, e só para o contrato em que valem. Sem textos fixos (condição/benefícios).
const R = (n, t, v) => [n, t, v];
const PADRAO = (av, af, sf, sv, rf, kids, rnv, rnf, extra) => [R('ANUAL VIP', 12, av * 12), R('SEMESTRAL FIT', 6, sf * 6), R('SEMESTRAL VIP', 6, sv * 6),
  R('RECORRENTE FIT', 'm', rf), ...(rnv ? [R('PLANO VIP ANUAL - RENOVAÇÃO', 13, rnv * 13)] : []), ...(rnf ? [R('PLANO FIT ANUAL - RENOVAÇÃO', rnf[1], rnf[0] * rnf[1])] : []),
  R('PLANO BASIC', 'm', 99.9), ...(kids ? [kids] : []), ...(extra || []), R('ANUAL FIT', 12, af * 12)];
// K89: o Funcional Kids de 1x R$ 89,90 é SERVIÇO no EVO, não contrato — não abre por link de checkout ("não disponível para
// venda online"), então fica fora do Balcão nessas unidades (teste de 16/12/2026).
const K150 = R('FUNCIONAL KIDS', 'm', 150), K89 = null, K150x1 = R('FUNCIONAL KIDS', 1, 150);
const SITE = {
  30: PADRAO(169.9, 149.9, 169.9, 189.9, 139.9, K89, 101.45, [92.22, 13]),
  34: PADRAO(169.9, 149.9, 169.9, 189.9, 139.9, K150, 101.45, [92.22, 13]),
  26: PADRAO(169.9, 149.9, 169.9, 189.9, 139.9, K150, 101.45, [92.22, 13]),
  27: PADRAO(169.9, 149.9, 159.9, 179.9, 139.9, K150, 101.45, [92.22, 13]),
  25: PADRAO(169.9, 149.9, 169.9, 189.9, 139.9, K150, 101.45, [92.22, 13]),
  38: PADRAO(169.9, 149.9, 169.9, 189.9, 139.9, K150, 101.45, [92.22, 13]),
  13: [R('SEMESTRAL FIT', 6, 1019.4), R('SEMESTRAL VIP', 6, 1139.4), R('ANUAL VIP', 12, 2158.8), R('RECORRENTE FIT', 'm', 139.9), R('PLANO BASIC', 'm', 99.9),
       K150x1, R('ANUAL VIP - RENOVAÇÃO', 13, 1318.85), R('ANUAL FIT - RENOVAÇÃO', 13, 1198.86), R('ANUAL FIT', 12, 1798.8)],
  16: PADRAO(179.9, 149.9, 169.9, 189.9, 139.9, K150, 101.45, [92.22, 13]),
  18: PADRAO(179.9, 149.9, 169.9, 189.9, 139.9, K89, 101.45, [99.9, 12]),
  29: PADRAO(179.9, 169.9, 169.9, 189.9, 139.9, K150x1, 101.45, [92.22, 13]),
  32: PADRAO(179.9, 149.9, 169.9, 189.9, 139.9, K150, 101.45, [92.22, 13]),
  33: PADRAO(179.9, 149.9, 169.9, 189.9, 139.9, K150, 101.45, [92.22, 13]),
  35: PADRAO(179.9, 149.9, 169.9, 189.9, 139.9, K150, 101.45, [92.22, 13]),
  36: PADRAO(179.9, 149.9, 169.9, 189.9, 139.9, K89, 101.45, [92.22, 13]),
  37: PADRAO(179.9, 149.9, 169.9, 189.9, 139.9, K150, 101.45, [92.22, 13]),
  40: PADRAO(179.9, 149.9, 169.9, 189.9, 139.9, K150, 101.45, [92.22, 13]),
  42: PADRAO(179.9, 169.9, 169.9, 189.9, 139.9, K150, null, null),
  41: [R('SEMESTRAL FIT', 6, 1199.4), R('SEMESTRAL VIP', 6, 1319.4), R('RECORRENTE FIT', 'm', 169.9), R('RECORRENTE VIP', 'm', 199.9), R('ANUAL VIP', 12, 2398.8),
       R('PLANO FIT ANUAL - RENOVAÇÃO', 13, 1318.85), R('PLANO BASIC', 'm', 99.9), R('ANUAL FIT', 12, 2038.8)],
  28: [R('SEMESTRAL FIT', 6, 1199.4), R('SEMESTRAL VIP', 6, 1319.4), R('RECORRENTE FIT', 'm', 169.9), R('RECORRENTE VIP', 'm', 199.9), R('PLANO VIP ANUAL - RENOVAÇÃO', 13, 1558.83),
       R('ANUAL VIP', 12, 2398.8), R('PLANO FIT ANUAL - RENOVAÇÃO', 13, 1318.85), R('PLANO BASIC', 'm', 99.9), K150, R('ANUAL FIT', 12, 2038.8)],
  44: [R('ANUAL VIP', 12, 1618.68), R('SEMESTRAL FIT', 6, 959.28), R('SEMESTRAL VIP', 6, 1079.28), R('RECORRENTE FIT', 'm', 119.9), R('PLANO VIP ANUAL - RENOVAÇÃO', 13, 1198.86),
       R('PLANO FIT ANUAL - RENOVAÇÃO', 13, 958.75), R('PLANO BASIC', 'm', 99.9), R('TRIMESTRAL FIT', 1, 389.6), R('PLANO FIT', 'm', 119.9), R('ANUAL FIT', 12, 2038.8)],
  39: [R('SEMESTRAL FIT', 6, 1199.4), R('SEMESTRAL VIP', 6, 1319.4), R('RECORRENTE FIT', 'm', 169.9), R('RECORRENTE VIP', 'm', 199.9), R('PLANO VIP ANUAL - RENOVAÇÃO', 13, 1558.83),
       R('ANUAL VIP', 12, 2398.8), R('PLANO FIT ANUAL - RENOVAÇÃO', 13, 1318.85), R('PLANO BASIC', 'm', 99.9), K150, R('ANUAL FIT', 12, 2038.8),
       R('PLANO VIP ANUAL - RENOVAÇÃO CALL', 13, 1318.85), R('PLANO FIT ANUAL - RENOVAÇÃO CALL', 13, 1078.74)],
  45: [R('SEMESTRAL FIT', 6, 1199.4), R('SEMESTRAL VIP', 6, 1319.4), R('RECORRENTE FIT', 'm', 169.9), R('RECORRENTE VIP', 'm', 199.9), R('ANUAL VIP', 12, 2398.8),
       R('PLANO BASIC', 'm', 99.9), K150, R('ANUAL FIT', 12, 2038.8)],
  43: [R('ANUAL VIP', 12, 2158.8), R('SEMESTRAL FIT', 6, 1019.4), R('SEMESTRAL VIP', 6, 1139.4), R('RECORRENTE FIT', 'm', 139.9), R('PLANO BASIC', 'm', 99.9), K150, R('ANUAL FIT', 12, 2038.8)],
  47: [R('ANUAL VIP', 12, 2158.8), R('SEMESTRAL FIT', 6, 1019.4), R('SEMESTRAL VIP', 6, 1139.4), R('RECORRENTE FIT', 'm', 139.9), R('RECORRENTE VIP', 'm', 169.9),
       R('PLANO BASIC', 'm', 99.9), K150, R('ANUAL FIT', 12, 2038.8)],
  49: [R('PLANO ANUAL', 12, 1318.8), R('PLANO VIP - ANUAL CARTÃO', 12, 1558.8), R('ANUAL VIP', 12, 2158.8), R('SEMESTRAL FIT', 6, 1019.4), R('SEMESTRAL VIP', 6, 1139.4),
       R('RECORRENTE FIT', 'm', 139.9), R('RECORRENTE VIP', 'm', 169.9), R('ANUAL VIP - LOTE 1', 12, 1198.8), R('PLANO FIT RECORRENTE', 'm', 139.9), R('ANUAL FIT - LOTE 1', 12, 948),
       R('PLANO BASIC', 'm', 99.9), K150, R('ANUAL FIT', 12, 1798.8)],
  46: [R('RECORRENTE FIT - LOTE 1', 'm', 139.9), R('RECORRENTE VIP - LOTE 1', 'm', 169.9), R('ANUAL VIP', 12, 2158.8), R('SEMESTRAL FIT', 6, 1019.4), R('SEMESTRAL VIP', 6, 1139.4),
       R('RECORRENTE FIT', 'm', 139.9), R('RECORRENTE VIP', 'm', 169.9), R('ANUAL FIT - LOTE 3', 12, 1198.8), R('ANUAL VIP - LOTE 3', 12, 1438.8), R('PLANO BASIC', 'm', 99.9),
       R('ANUAL FIT', 12, 1798.8)],
  51: [R('RECORRENTE FIT - LOTE 1', 'm', 139.9), R('RECORRENTE VIP - LOTE 1', 'm', 169.9), R('ANUAL VIP', 12, 1558.8),   // 16/12: sem Anual FIT/VIP - Lote 1
       R('SEMESTRAL FIT', 6, 719.4), R('SEMESTRAL VIP', 6, 839.4), R('RECORRENTE FIT', 'm', 139.9), R('RECORRENTE VIP', 'm', 179.9), R('PLANO BASIC', 'm', 99.9), K150, R('ANUAL FIT', 12, 1318.8)],
  48: [R('ANUAL FIT - LOTE 1', 12, 958.8), R('ANUAL VIP - LOTE 1', 12, 1198.8), R('RECORRENTE VIP - LOTE 1', 'm', 169.9), R('RECORRENTE FIT - LOTE 1', 'm', 139.9), R('PLANO VIP - ANUAL CARTÃO', 12, 1558.8),
       R('PLANO VIP + NUTRI - RECORRENTE', 'm', 179.9), R('PLANO VIP - ON LINE - SDR LOTE 1', 'm', 179.9), R('PLANO VIP ANUAL', 12, 1198.8), R('PLANO ANUAL', 12, 1318.8),
       R('PLANO FIT RECORRENTE', 'm', 139.9), R('PLANO FIT - ON LINE - SDR LOTE 1', 'm', 139.9), R('PLANO FIT ANUAL - RENOVAÇÃO', 13, 958.75), K150, R('ANUAL FIT', 12, 1798.8)],
};
// Vouchers da campanha (16/12/2026), já no link e no preço do cartão: UBLACK no Anual FIT, ANUAL no Anual VIP e
// SEMESTRAL no Semestral FIT/VIP. O EVO não informa esses vouchers na consulta que o GitHub usa, então o desconto de
// cada unidade veio do teste no checkout (16/12/2026). null = o voucher não vale nessa unidade.
const VOUCHER_PLANO = { 'ANUAL FIT': 'UBLACK', 'ANUAL VIP': 'ANUAL', 'SEMESTRAL FIT': 'SEMESTRAL', 'SEMESTRAL VIP': 'SEMESTRAL' };
const DESC_PADRAO = { UBLACK: 720, ANUAL: 600, SEMESTRAL: 300 };
const DESC_UNIDADE = { 25: { SEMESTRAL: 360 }, 26: { SEMESTRAL: 360 }, 30: { SEMESTRAL: 360 }, 34: { SEMESTRAL: 360 }, 38: { SEMESTRAL: 360 },
  27: { SEMESTRAL: null }, 48: { UBLACK: 600 },
  51: { UBLACK: null, ANUAL: null, SEMESTRAL: null } };   // 16/12: São João Batista sem voucher
const SEM_VOUCHER = new Set([51]);
const descDe = (id, cod) => { const u = DESC_UNIDADE[id] || {}; return cod in u ? u[cod] : DESC_PADRAO[cod]; };

const ARQ_EVO = process.env.BALCAO_EVO || '/tmp/balcao-evo.json';
const sem = t => (t || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toUpperCase().replace(/\s+/g, ' ').trim();
let evo = null;
try { evo = JSON.parse(fs.readFileSync(ARQ_EVO, 'utf8')); } catch (e) { console.log('Balcão: sem leitura do EVO desta vez, planos ficam como estão'); }
const conta = { unidades: 0, planos: 0, naoAchados: [], vouchers: 0 };
if (evo) {
  const catalogo = {};
  for (const u of B.unidades || []) {
    const e = evo[String(u.idBranch)], site = SITE[u.idBranch];
    if (!e || !(e.contratos || []).length || !site) continue;   // sem leitura do EVO: a unidade fica como estava
    const planos = [];
    for (const [nome, tipo, ref] of site) {
      const cands = e.contratos.filter(m => sem(m.nome) === sem(nome));
      const m = cands.find(c => Math.abs((c.valor || 0) - ref) < 1.5) || cands.sort((a, b) => b.id - a.id)[0];
      if (!m) { conta.naoAchados.push(`${u.idBranch}:${nome}`); continue; }
      if (/FUNCIONAL KIDS/.test(sem(m.nome))) continue;   // 16/12/2026: Kids é vendido direto no EVO, sem link no Balcão
      const mensal = tipo === 'm';
      const chave = 'p' + m.id + (/RENOV/.test(sem(m.nome)) ? '_renov' : '');
      catalogo[chave] = { chave, nome: m.nome, tipo: mensal ? 'recorrente' : 'fidelidade', linha: /\bVIP\b/.test(sem(m.nome)) ? 'VIP' : 'FIT', argumento: '', beneficios: [] };
      const n = mensal ? 0 : (tipo === 13 ? 12 : tipo);   // 16/12/2026: renovação em 13x aparece em 12x para o consultor
      planos.push({ chave, idMembership: m.id, nome: m.nome, valor: m.valor, duracao: n, parcelas: mensal ? null : n,
        matricula: m.matricula, promo: mensal ? m.promo : null });
    }
    if (!planos.length) continue;
    // Pré-venda (Bombinhas, São Francisco do Sul e Cidade Nova): o Anual FIT/VIP de lote vem antes de tudo.
    const PRE_VENDA = new Set([46, 48, 49]);
    // 16/12/2026: mesma ordem em todas as unidades, FIT antes de VIP em cada grupo:
    // Anual → Anual de lote → Semestral → Recorrente → Recorrente de lote → Renovação → Renovação CALL → o resto (na ordem do site)
    const grupo = n => {
      n = sem(n);
      const lote = /LOTE/.test(n), renov = /RENOV/.test(n);
      if (renov) return /CALL/.test(n) ? 7 : 6;
      if (/^ANUAL (FIT|VIP)( - LOTE \d+)?$/.test(n)) return lote ? (PRE_VENDA.has(u.idBranch) ? 0 : 2) : 1;
      if (/^SEMESTRAL (FIT|VIP)$/.test(n)) return 3;
      if (/^RECORRENTE (FIT|VIP)( - LOTE \d+)?$/.test(n)) return lote ? 5 : 4;
      return 9;
    };
    const lado = n => (/\bVIP\b/.test(sem(n)) ? 1 : 0);
    planos.forEach((p, i) => { p._i = i; });
    planos.sort((a, b) => grupo(a.nome) - grupo(b.nome) || (grupo(a.nome) < 9 ? lado(a.nome) - lado(b.nome) : 0) || a._i - b._i);
    planos.forEach(p => { delete p._i; });
    u.planos = planos;
    conta.unidades++; conta.planos += planos.length;
    // vouchers válidos no EVO, só nos planos com fidelidade em que valem (no mensal o EVO não diz por quantos meses)
    u.vouchers = (e.vouchers || []).map(v => {
      const regras = {};
      for (const pl of planos) if (pl.duracao && v.ids.includes(pl.idMembership) && v.valor != null)
        regras[pl.chave] = { tipo: /percent/i.test(v.tipo || '') ? 'percentage' : 'Value', valor: v.valor, meses: null, codigo: v.codigo, expira: v.expira };
      return { codigo: v.codigo, regras };
    }).filter(v => Object.keys(v.regras).length);
    if (SEM_VOUCHER.has(u.idBranch)) u.vouchers = [];
    conta.vouchers += u.vouchers.length;
    u.zero = {}; u.fixo = {}; u.boleto = {}; u.semVoucher = []; u.foco = false;
    for (const pl of planos) {
      const cod = VOUCHER_PLANO[sem(pl.nome)], d = cod && descDe(u.idBranch, cod);
      if (d) { u.fixo[pl.chave] = { tipo: 'Value', valor: d, meses: null, codigo: cod, expira: '' }; conta.fixos = (conta.fixos || 0) + 1; }
    }
  }
  if (conta.unidades) B.planos = (B.planos || []).concat(Object.values(catalogo).filter(c => !(B.planos || []).some(p => p.chave === c.chave)));
  B.geradoEm = new Date().toLocaleString('pt-BR', { timeZone: 'America/Sao_Paulo', dateStyle: 'short', timeStyle: 'short' }).replace(',', '') + ' (EVO)';
  console.log(`Balcão × EVO: ${conta.unidades} unidades, ${conta.planos} planos com preço do EVO, ${conta.vouchers} vouchers válidos, ${conta.fixos || 0} planos com voucher da campanha` +
    (conta.naoAchados.length ? ` | NÃO ACHADOS no EVO: ${conta.naoAchados.join(', ')}` : ''));
}

const iv = crypto.randomBytes(12), c = crypto.createCipheriv('aes-256-gcm', k, iv);
fs.writeFileSync(arq, Buffer.concat([iv, c.update(Buffer.from(JSON.stringify(B))), c.final(), c.getAuthTag()]));
// Balcão sem a senha das TVs (15/12/2026): a mesma versão vai aberta em balcao-aberto.json, que a página lê direto.
// Só o que o consultor vê no Balcão (unidades, planos, preços, links de venda); sem o código EVO dos consultores.
// "Minha comissão" continua fechada com a senha de cada um (op-*.enc).
const aberto = Object.assign({}, B, { operadores: (B.operadores || []).map(o => ({ chave: o.chave, nome: o.nome })) });
fs.writeFileSync(require('path').join(require('path').dirname(arq), 'balcao-aberto.json'), JSON.stringify(aberto));
console.log(`Balcão ajustado: consultores ${antes} → ${B.operadores.length}, links retirados ${tirados}, links trocados ${trocados}`);
