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

const iv = crypto.randomBytes(12), c = crypto.createCipheriv('aes-256-gcm', k, iv);
fs.writeFileSync(arq, Buffer.concat([iv, c.update(Buffer.from(JSON.stringify(B))), c.final(), c.getAuthTag()]));
// Balcão sem a senha das TVs (15/12/2026): a mesma versão vai aberta em balcao-aberto.json, que a página lê direto.
// Só o que o consultor vê no Balcão (unidades, planos, preços, links de venda); sem o código EVO dos consultores.
// "Minha comissão" continua fechada com a senha de cada um (op-*.enc).
const aberto = Object.assign({}, B, { operadores: (B.operadores || []).map(o => ({ chave: o.chave, nome: o.nome })) });
fs.writeFileSync(require('path').join(require('path').dirname(arq), 'balcao-aberto.json'), JSON.stringify(aberto));
console.log(`Balcão ajustado: consultores ${antes} → ${B.operadores.length}, links retirados ${tirados}, links trocados ${trocados}`);
