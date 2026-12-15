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
  links: { '48': { felipe: 'MEZJ68FhS3OdGLkm9FWf2A%5BEQUAL%5D%5BEQUAL%5D' } },   // São Francisco do Sul: página CALLCENTER - FELIPE (15/12)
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

// ---- planos com o que está no EVO agora (coletor/balcao_evo.py grava o arquivo durante a coleta) — 15/12/2026
// Para cada plano do Balcão: confere se o contrato ainda é do mesmo tipo (FIT/VIP, recorrente/semestral/anual/
// renovação, com ou sem lote); se o EVO trocou o contrato, procura o certo; puxa preço, matrícula, promoção e nome.
// Voucher vencido ou que não vale mais para o contrato sai do link. Plano que não existe mais na unidade sai do Balcão.
const ARQ_EVO = process.env.BALCAO_EVO || '/tmp/balcao-evo.json';
const sem = t => (t || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toUpperCase();
const NAO = /KIDS|BASIC|SDR|FUNCIONAL|PERSONAL|TESTE|FAMILIA|DIARIA|CORTESIA|CONVENIO|EMPRESA|PARCEIR|GYMPASS|WELLHUB|TOTALPASS|ESTUDANTE|BOLETO|DCC|TRANSFER|AGREGADO|DEPENDENTE/;
function tipoNome(n) {
  n = sem(n);
  return { linha: /\bVIP\b/.test(n) ? 'VIP' : /\bFIT\b/.test(n) ? 'FIT' : null,
    tipo: /RENOV/.test(n) ? 'RENOV' : /ANUAL/.test(n) ? 'ANUAL' : /SEMESTRAL/.test(n) ? 'SEMESTRAL' : /RECORRENTE/.test(n) ? 'RECORRENTE' : null,
    lote: /LOTE\s*\d/.test(n), fora: NAO.test(n) };
}
function tipoChave(c) {
  return { linha: /vip/.test(c) ? 'VIP' : 'FIT',
    tipo: /renov/.test(c) ? 'RENOV' : /^a(fit|vip)|^anual/.test(c) ? 'ANUAL' : /^sem/.test(c) ? 'SEMESTRAL' : 'RECORRENTE',
    lote: /lote/.test(c) };
}
const combina = (c, nome) => { const a = tipoChave(c), b = tipoNome(nome); return !b.fora && a.linha === b.linha && a.tipo === b.tipo && a.lote === b.lote; };
const extra = n => (/PIX/.test(sem(n)) ? 1 : 0);
let evo = null;
try { evo = JSON.parse(fs.readFileSync(ARQ_EVO, 'utf8')); } catch (e) { console.log('Balcão: sem leitura do EVO desta vez, planos ficam como estão'); }
const conta = { conferidos: 0, trocados: 0, precos: 0, saiu: 0, vouchersFora: 0 };
if (evo) for (const u of B.unidades || []) {
  const e = evo[String(u.idBranch)];
  if (!e || !(e.contratos || []).length) continue;
  const porId = Object.fromEntries(e.contratos.map(m => [m.id, m]));
  const novos = [];
  for (const pl of u.planos || []) {
    if (pl.faltando) continue;
    let m = porId[pl.idMembership];
    if (!m || !combina(pl.chave, m.nome)) {
      const cands = e.contratos.filter(x => combina(pl.chave, x.nome)).sort((a, b) => extra(a.nome) - extra(b.nome) || a.nome.length - b.nome.length);
      m = cands[0];
      if (!m) { conta.saiu++; continue; }
      conta.trocados++;
    }
    conta.conferidos++;
    const antes = JSON.stringify([pl.idMembership, pl.valor, pl.matricula, pl.promo]);
    Object.assign(pl, { idMembership: m.id, nome: m.nome, valor: m.valor, duracao: m.duracao, parcelas: m.parcelas, matricula: m.matricula, promo: m.promo });
    if (JSON.stringify([pl.idMembership, pl.valor, pl.matricula, pl.promo]) !== antes) conta.precos++;
    novos.push(pl);
  }
  u.planos = novos;
  // vouchers: só fica o que o EVO diz que está válido e vale para o contrato do plano
  const vale = (codigo, idM) => (e.vouchers || []).find(v => sem(v.codigo) === sem(codigo) && v.ids.includes(idM));
  const idDe = Object.fromEntries(novos.map(p => [p.chave, p.idMembership]));
  const limpa = regras => {
    for (const [ch, r] of Object.entries(regras || {})) {
      const v = idDe[ch] && vale(r.codigo, idDe[ch]);
      if (!v) { delete regras[ch]; conta.vouchersFora++; continue; }
      if (v.tipo === 'Value' && v.valor != null) r.valor = v.valor;
      r.expira = v.expira || r.expira;
    }
  };
  for (const v of u.vouchers || []) limpa(v.regras);
  u.vouchers = (u.vouchers || []).filter(v => Object.keys(v.regras || {}).length);
  limpa(u.zero); limpa(u.fixo);
}
if (evo) console.log(`Balcão × EVO: ${conta.conferidos} planos conferidos, ${conta.trocados} com contrato trocado, ${conta.precos} com preço/contrato atualizado, ${conta.saiu} saíram (não existem mais), ${conta.vouchersFora} vouchers vencidos/fora do contrato retirados`);
if (evo) B.geradoEm = new Date().toLocaleString('pt-BR', { timeZone: 'America/Sao_Paulo', dateStyle: 'short', timeStyle: 'short' }).replace(',', '') + ' (EVO)';

const iv = crypto.randomBytes(12), c = crypto.createCipheriv('aes-256-gcm', k, iv);
fs.writeFileSync(arq, Buffer.concat([iv, c.update(Buffer.from(JSON.stringify(B))), c.final(), c.getAuthTag()]));
// Balcão sem a senha das TVs (15/12/2026): a mesma versão vai aberta em balcao-aberto.json, que a página lê direto.
// Só o que o consultor vê no Balcão (unidades, planos, preços, links de venda); sem o código EVO dos consultores.
// "Minha comissão" continua fechada com a senha de cada um (op-*.enc).
const aberto = Object.assign({}, B, { operadores: (B.operadores || []).map(o => ({ chave: o.chave, nome: o.nome })) });
fs.writeFileSync(require('path').join(require('path').dirname(arq), 'balcao-aberto.json'), JSON.stringify(aberto));
console.log(`Balcão ajustado: consultores ${antes} → ${B.operadores.length}, links retirados ${tirados}, links trocados ${trocados}`);
