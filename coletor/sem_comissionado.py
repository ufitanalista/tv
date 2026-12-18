"""Vendas sem comissionado (pedido de 16/12/2026).

Toda venda do EVO, em qualquer unidade, que entrou SEM comissionado e SEM vendedor (ex.: compra pelo site, como a
venda 655024 de Bombinhas, que o cliente disse ter feito pelo link do Marcus). O painel guarda as dos últimos 7 dias
e, para cada uma, procura o mesmo cliente (código ou nome) entre as vendas e links do time: se achar, mostra de qual
consultor provavelmente era ("pista"), para alguém conferir e corrigir o comissionado no EVO.

Só aponta: não muda ranking nem comissão. A coleta já lê as vendas do dia; aqui só se guarda o que veio sem dono.
"""
import time
import unicodedata
from datetime import datetime, timedelta

DIAS = 7


def _n(t):
    t = unicodedata.normalize('NFD', t or '').encode('ascii', 'ignore').decode().upper()
    return ' '.join(t.split())


def atualizar(guarda, sem_dono, do_time, nome_por_id, unidades, recuperadas=()):
    """sem_dono: vendas resumidas (coletor_core.resumir) sem comissionado nem vendedor, lidas nesta coleta.
    do_time: vendas e links do time (para a pista)."""
    g = guarda.ler('sem_dono') or {}
    itens = {int(k): v for k, v in (g.get('itens') or {}).items()}
    agora = datetime.now().astimezone().isoformat(timespec='seconds')
    for v in sem_dono:
        antigo = itens.get(v['id']) or {}
        itens[v['id']] = dict(v, unidade=unidades.get(v.get('idBranch'), f"unidade {v.get('idBranch')}"),
                              visto=antigo.get('visto') or agora)
    limite = (datetime.now() - timedelta(days=DIAS)).isoformat()[:10]
    itens = {k: v for k, v in itens.items() if (v.get('venda') or '')[:10] >= limite and k not in set(recuperadas)}

    # pista: o mesmo cliente tem venda ou link de alguém do time (código do cliente ou nome completo igual)
    por_cod, por_nome = {}, {}
    for t in do_time:
        for c in t.get('cods') or []:
            por_cod.setdefault(c, []).append(t)
        if t.get('cliente'):
            por_nome.setdefault(_n(t['cliente']), []).append(t)
    for v in itens.values():
        achados = [t for c in v.get('cods') or [] for t in por_cod.get(c, [])] or por_nome.get(_n(v.get('cliente')), [])
        achados = [t for t in achados if t['id'] != v['id']]
        if achados:
            t = max(achados, key=lambda x: x.get('venda') or '')
            v['pista'] = {'quem': nome_por_id.get(t['idEmployee']) or f"colaborador {t['idEmployee']}", 'id': t['id'],
                          'venda': t.get('venda'), 'pago': t.get('pago'), 'plano': t.get('plano')}
        else:
            v.pop('pista', None)
    guarda.gravar('sem_dono', {'itens': {str(k): v for k, v in itens.items()}})
    lista = sorted(itens.values(), key=lambda x: x.get('venda') or '', reverse=True)
    return {'em': agora, 'dias': DIAS, 'itens': lista}
