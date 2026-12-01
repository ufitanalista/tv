"""Conferência das vendas pagas do mês com o EVO (Painel do Gestor, aba Conferência).

O ranking guarda cada venda paga e não olha mais para ela. Em 30/11/2026 a conferência à mão achou vendas
contadas como pagas que, no EVO, tinham sido apagadas, tiveram a cobrança do cartão cancelada ou nunca tiveram
recebimento (PIX automático com forma "Nenhum"), além de vendas duplicadas. Este módulo só APONTA esses casos:
não tira nada do ranking nem da comissão (quem decide é a gestão).

A cada coleta confere até POR_CICLO vendas, começando pelas que estão há mais tempo sem conferir; cada venda
é conferida de novo a cada REVER_HORAS. O resultado fica no estado ('conferencia') e vai para gestao.json.
"""
import time
import urllib.error
from datetime import datetime

POR_CICLO = 60
REVER_HORAS = 6
JANELA_DUPLICADA_SEG = 180


def _situacao(s):
    """Lê uma venda do EVO (com recebíveis) e diz se ainda está paga. None = tudo certo."""
    if s.get('removed') or s.get('removalDate'):
        return 'apagada', 'Venda apagada no EVO'
    recs = [x for x in (s.get('receivables') or []) if not x.get('cancellationDate')]
    if not s.get('receivables'):
        return 'semRecebimento', 'Sem recebimento no EVO (forma "Nenhum")'
    pagas = [x for x in recs if (x.get('status') or {}).get('id') == 2]
    if not pagas:
        canc = any(x.get('cancellationDate') for x in (s.get('receivables') or []))
        if canc:
            return 'pagamentoCancelado', 'Cobrança cancelada no EVO (virou saldo devedor)'
        return 'semPagamento', 'Sem parcela paga no EVO'
    return None


def duplicadas(vendas):
    """Mesmo cliente, mesmo valor, mesmo atendente, lançadas com menos de 3 min de diferença."""
    out, grupos = [], {}
    for v in vendas:
        chave = ((v.get('cliente') or '').strip().lower(), round(v.get('valor') or 0, 2), v.get('idEmployee'))
        grupos.setdefault(chave, []).append(v)
    for g in grupos.values():
        if len(g) < 2 or not (g[0].get('cliente') or '').strip():
            continue
        g.sort(key=lambda v: v.get('venda') or '')
        for a, b in zip(g, g[1:]):
            try:
                dif = abs((datetime.fromisoformat(b['venda']) - datetime.fromisoformat(a['venda'])).total_seconds())
            except (KeyError, ValueError):
                continue
            if dif <= JANELA_DUPLICADA_SEG:
                out.append((b, a))
    return out


def conferir(get, guarda, vendas, agora=None):
    """vendas: as vendas pagas do mês (formato de coletor_core.resumir, com 'operador').
    Devolve {'em', 'conferidas', 'total', 'itens': [...]}, cada item com id, operador, cliente, valor, quando, tipo, motivo."""
    agora = agora or time.time()
    c = guarda.ler('conferencia') or {}
    mes = datetime.now().strftime('%Y-%m')
    if c.get('mes') != mes:
        c = {'mes': mes, 'vendas': {}}
    ids = {str(v['id']) for v in vendas}
    c['vendas'] = {k: x for k, x in c['vendas'].items() if k in ids}

    fila = sorted(vendas, key=lambda v: c['vendas'].get(str(v['id']), {}).get('em', 0))
    feitas = 0
    for v in fila:
        k = str(v['id'])
        if agora - c['vendas'].get(k, {}).get('em', 0) < REVER_HORAS * 3600:
            continue
        if feitas >= POR_CICLO:
            break
        try:
            s = get(f"/api/v2/sales/{v['id']}?showReceivables=true")
            r = _situacao(s or {})
        except urllib.error.HTTPError as e:
            corpo = e.read().decode('utf-8', 'replace').lower()
            if e.code in (400, 404) and 'not found' in corpo:
                r = ('apagada', 'Não existe mais no EVO (apagada)')
            else:
                continue
        except Exception:  # EVO instável: tenta no próximo ciclo
            continue
        c['vendas'][k] = {'em': agora, 'r': list(r) if r else None}
        feitas += 1
    guarda.gravar('conferencia', c)

    por_id = {str(v['id']): v for v in vendas}
    itens = []
    for k, x in c['vendas'].items():
        if x.get('r') and k in por_id:
            v = por_id[k]
            if x['r'][0] == 'semRecebimento' and not v.get('valor'):
                continue  # venda a R$ 0 (permuta, cortesia): não tem mesmo o que receber
            itens.append(_item(v, x['r'][0], x['r'][1]))
    # Venda apagada e refeita: o cliente tem outra venda paga que está certa no EVO. Diz qual é, para ficar claro
    # que o cliente está ok e que o problema é a venda antiga ainda contar no ranking (conta em dobro).
    apagadas = {str(i['id']) for i in itens if i['tipo'] == 'apagada'}
    com_problema = {str(i['id']) for i in itens}
    for i in itens:
        if i['tipo'] != 'apagada':
            continue
        nome = (i['cliente'] or '').strip().lower()
        outras = [v for v in vendas if nome and str(v['id']) not in com_problema
                  and (v.get('cliente') or '').strip().lower() == nome]
        if outras:
            o = max(outras, key=lambda v: v.get('quando') or '')
            i['motivo'] = (f"Apagada no EVO e refeita na venda {o['id']} ({(o.get('quando') or '')[8:10]}/{(o.get('quando') or '')[5:7]}, "
                           f"que está certa). O cliente está ok; esta venda antiga ainda conta no ranking, em dobro")
            i['refeitaEm'] = o['id']
    for b, a in duplicadas(vendas):
        if str(a['id']) in apagadas or str(b['id']) in apagadas:
            continue  # a outra já foi apagada no EVO: aparece como apagada, não como duplicada
        itens.append(_item(b, 'duplicada', f"Possível duplicada da venda {a['id']} (mesmo cliente, valor e horário)"))
    itens.sort(key=lambda i: (i['operador'], i['quando']))
    return {'em': datetime.now().astimezone().isoformat(timespec='seconds'),
            'conferidas': sum(1 for k in ids if k in c['vendas']), 'total': len(ids), 'itens': itens}


def _item(v, tipo, motivo):
    return {'id': v['id'], 'operador': v.get('operador') or '', 'cliente': v.get('cliente') or '',
            'valor': v.get('valor') or 0, 'quando': (v.get('quando') or '')[:16], 'plano': v.get('plano') or '',
            'unidade': v.get('unidade') or '', 'tipo': tipo, 'motivo': motivo}
