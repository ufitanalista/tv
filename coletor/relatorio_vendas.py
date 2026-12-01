"""Relatório de vendas (relatorio-vendas.html, senha do DP/gestor): todas as vendas pagas do call center desde
RELATORIO_DESDE, com código do aluno, nome completo, unidade, plano, valor e forma de pagamento.

Base: as mesmas vendas da comissão (dp['historicoVendas']: pagas, contadas pela data do pagamento, boleto = só o
1º boleto, ajustes de vendedor e vendas dadas como ganhas). O que o painel não guardava (código do aluno, nome
completo e forma de pagamento) é buscado uma vez por venda no EVO (/api/v2/sales/{id}) e fica guardado em
'relvendas' — venda paga não muda; na 1ª carga vai aos poucos (POR_CICLO por coleta).
"""
import time

RELATORIO_DESDE = '2026-11-01'
POR_CICLO = 90

# EVO: paymentType.id → nome (só para quando o EVO não manda o nome)
FORMAS = {5: 'Boleto'}


def _forma(recs):
    pagos = [x for x in recs if (x.get('status') or {}).get('id') == 2 and not x.get('cancellationDate')]
    nomes = []
    for x in pagos or recs:
        t = x.get('paymentType') or {}
        n = (t.get('name') or t.get('description') or FORMAS.get(t.get('id')) or (f"Tipo {t.get('id')}" if t.get('id') else '')).strip()
        n = n[:1].upper() + n[1:] if n else ''
        if n and n not in nomes:
            nomes.append(n)
    return ' + '.join(nomes) or 'Sem recebimento'


def _extra(s):
    m = s.get('member') or s.get('prospect') or {}
    nome = (m.get('name') or ' '.join(filter(None, [m.get('firstName'), m.get('lastName')]))) if isinstance(m, dict) else ''
    cod, tipo = None, ''
    for campo, t in (('idMember', 'Aluno'), ('idProspect', 'Oportunidade')):
        val = s.get(campo) or (s.get('member') or {}).get(campo) or (s.get('prospect') or {}).get(campo)
        if val:
            cod, tipo = val, t
            break
    return {'codigo': cod, 'tipo': tipo, 'nome': ' '.join(p.capitalize() for p in (nome or '').split()),
            'forma': _forma(s.get('receivables') or [])}


def montar(get, guarda, historico, atualizado_em, dp=None):
    vendas = sorted((v for v in historico if (v.get('quando') or '')[:10] >= RELATORIO_DESDE),
                    key=lambda v: v['quando'], reverse=True)
    c = guarda.ler('relvendas') or {}
    if c.get('desde') != RELATORIO_DESDE:
        c = {'desde': RELATORIO_DESDE, 'extra': {}}
    extra, feitos, mudou = c['extra'], 0, False
    for v in vendas:
        k = str(v['id'])
        if k in extra:
            continue
        if feitos >= POR_CICLO:
            break
        try:
            extra[k] = _extra(get(f"/api/v2/sales/{v['id']}?showReceivables=true"))
            mudou = True
        except Exception as e:  # venda apagada ou EVO fora: tenta no próximo ciclo
            print('relatório: venda', v['id'], 'sem resposta do EVO:', type(e).__name__)
        feitos += 1
        time.sleep(0.2)
    if mudou:
        guarda.gravar('relvendas', c)
    saida = []
    for v in vendas:
        e = extra.get(str(v['id'])) or {}
        saida.append({
            'id': v['id'], 'pago': v['quando'], 'venda': v.get('venda') or v['quando'],
            'codigo': e.get('codigo'), 'tipo': e.get('tipo', ''),
            'nome': e.get('nome') or v.get('cliente', ''), 'unidade': v.get('unidade') or '—',
            'plano': v.get('plano', ''), 'valor': v.get('valor') or 0,
            'forma': e.get('forma') or 'Buscando no EVO…', 'operador': v.get('operador', ''),
        })
    # dias trabalhados de cada vendedor (ligações no ramal ou venda no dia; mesmo critério da comissão do DP):
    # a meta de cada um no relatório = faixa × dias que ELE trabalhou no período
    dias = {}
    if dp:
        import comissao_ops
        meses = sorted({v['pago'][:7] for v in saida} | {atualizado_em[:7]} if atualizado_em else {v['pago'][:7] for v in saida})
        for nome in sorted({v['operador'] for v in saida if v['operador']}):
            d = set()
            for m in meses:
                d |= {x for x in comissao_ops._dias_trabalhados(dp, nome, m) if x >= RELATORIO_DESDE}
            d |= {v['pago'][:10] for v in saida if v['operador'] == nome}
            dias[nome] = sorted(d)
    return {'atualizadoEm': atualizado_em, 'desde': RELATORIO_DESDE, 'vendas': saida, 'diasTrabalhados': dias,
            'faltam': sum(1 for v in vendas if str(v['id']) not in extra)}
