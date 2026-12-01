"""Conferência das vendas pagas dos últimos 7 dias com o EVO (Painel do Gestor, aba Conferência).

O ranking guarda cada venda paga e não olha mais para ela. Em 30/11/2026 a conferência à mão achou vendas
contadas como pagas que, no EVO, tinham sido apagadas, tiveram a cobrança do cartão cancelada ou nunca tiveram
recebimento (PIX automático com forma "Nenhum"), além de vendas duplicadas. Este módulo só APONTA esses casos:
não tira nada do ranking nem da comissão (quem decide é a gestão).

Janela: só as vendas pagas nos últimos DIAS dias (pedido de 30/11/2026); a janela anda sozinha todo dia.
A cada coleta confere até POR_CICLO vendas, começando pelas que estão há mais tempo sem conferir; cada venda
é conferida de novo a cada REVER_HORAS.

Antes de apontar uma venda, procura o CLIENTE no EVO em todas as unidades: quando a venda é apagada e refeita,
o código do cliente costuma mudar (oportunidade → aluno, ex.: Miguel de Barros Barreto, venda 635422 apagada e
refeita na 637181). Por isso a busca é pelo código do cliente OU pelo nome completo (sem acento, maiúsculas ou
espaços sobrando); quando a TV só tem o primeiro e o último nome, compara esses dois. Se o cliente tem outra venda
paga e certa, a venda não é dada como errada: aparece como "refeita", dizendo qual venda vale.
"""
import time
import unicodedata
import urllib.error
from datetime import datetime, timedelta

DIAS = 7
POR_CICLO = 60
REVER_HORAS = 6
JANELA_DUPLICADA_SEG = 180
BUSCA_DIAS_ANTES = 3  # a venda refeita pode ser lançada até alguns dias antes do pagamento da antiga


def _norm(t):
    t = unicodedata.normalize('NFKD', t or '').encode('ascii', 'ignore').decode().lower()
    return ' '.join(t.split())


def _primeiro_ultimo(n):
    p = _norm(n).split()
    return ' '.join(p[:1] + p[-1:]) if len(p) > 1 else ' '.join(p)


def _cliente(s):
    """Nome completo e códigos (aluno/oportunidade) do cliente de uma venda do EVO."""
    m = s.get('member') or s.get('prospect') or {}
    nome = (m.get('name') or ' '.join(filter(None, [m.get('firstName'), m.get('lastName')]))) if isinstance(m, dict) else ''
    cods = []
    for campo, pref in (('idMember', 'm'), ('idProspect', 'p')):
        val = s.get(campo) or (s.get('member') or {}).get(campo) or (s.get('prospect') or {}).get(campo)
        if val:
            cods.append(f'{pref}{val}')
    return _norm(nome), cods


def _paga(s):
    return any((x.get('status') or {}).get('id') == 2 and not x.get('cancellationDate') for x in s.get('receivables') or [])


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


class _VendasEVO:
    """Todas as vendas do EVO (todas as unidades e atendentes) de um dia, lidas uma vez por coleta."""

    def __init__(self, get):
        self.get, self.dias = get, {}

    def do_dia(self, dia):
        if dia not in self.dias:
            out, skip = [], 0
            while True:
                p = self.get(f'/api/v2/sales?dateSaleStart={dia}&dateSaleEnd={dia}&take=100&skip={skip}&showReceivables=true')
                if not p:
                    break
                out += p
                skip += len(p)
                time.sleep(0.25)
            self.dias[dia] = out
        return self.dias[dia]

    def procurar(self, id_venda, nome, cods, desde):
        """Outra venda paga e não apagada do mesmo cliente (código ou nome completo), de `desde` até hoje."""
        alvo, curto = _norm(nome), _primeiro_ultimo(nome)
        dia, hoje, achadas = desde, datetime.now().date(), []
        while dia <= hoje:
            for s in self.do_dia(dia.isoformat()):
                if str(s.get('idSale')) == str(id_venda) or s.get('removed') or s.get('removalDate') or not _paga(s):
                    continue
                n, c = _cliente(s)
                if (cods and set(cods) & set(c)) or (alvo and (n == alvo or (len(alvo.split()) <= 2 and _primeiro_ultimo(n) == curto))):
                    achadas.append(s)
            dia += timedelta(days=1)
        return max(achadas, key=lambda s: s.get('saleDate') or '') if achadas else None


def duplicadas(vendas):
    """Mesmo cliente, mesmo valor, mesmo atendente, lançadas com menos de 3 min de diferença."""
    out, grupos = [], {}
    for v in vendas:
        chave = (_norm(v.get('cliente')), round(v.get('valor') or 0, 2), v.get('idEmployee'))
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
    """vendas: as vendas pagas (formato de coletor_core.resumir, com 'operador'); usa só as pagas nos últimos DIAS dias.
    Devolve {'em', 'dias', 'desde', 'conferidas', 'total', 'itens': [...]}."""
    agora = agora or time.time()
    desde = (datetime.now() - timedelta(days=DIAS)).date()
    vendas = [v for v in vendas if (v.get('quando') or '')[:10] >= desde.isoformat()]
    c = guarda.ler('conferencia') or {}
    if c.get('regra') != 'janela-7-dias-cliente':
        c = {'regra': 'janela-7-dias-cliente', 'vendas': {}}
    ids = {str(v['id']) for v in vendas}
    c['vendas'] = {k: x for k, x in c['vendas'].items() if k in ids}
    evo = _VendasEVO(get)

    fila = sorted(vendas, key=lambda v: c['vendas'].get(str(v['id']), {}).get('em', 0))
    feitas = 0
    for v in fila:
        k = str(v['id'])
        ant = c['vendas'].get(k, {})
        if agora - ant.get('em', 0) < REVER_HORAS * 3600:
            continue
        if feitas >= POR_CICLO:
            break
        nome, cods = ant.get('nome') or v.get('cliente') or '', ant.get('cods') or []
        try:
            s = get(f"/api/v2/sales/{v['id']}?showReceivables=true") or {}
            n, cc = _cliente(s)
            nome, cods = n or nome, cc or cods  # guarda o nome completo: se a venda sumir depois, ainda dá para achar o cliente
            r = _situacao(s)
        except urllib.error.HTTPError as e:
            corpo = e.read().decode('utf-8', 'replace').lower()
            if e.code in (400, 404) and 'not found' in corpo:
                r = ('apagada', 'Não existe mais no EVO (apagada)')
            else:
                continue
        except Exception:  # EVO instável: tenta no próximo ciclo
            continue
        nova = None
        if r:
            try:
                base = datetime.fromisoformat((v.get('venda') or v.get('quando'))[:10]).date()
                o = evo.procurar(v['id'], nome, cods, base - timedelta(days=BUSCA_DIAS_ANTES))
            except Exception:
                continue  # sem conseguir procurar o cliente, não aponta nada agora
            if o:
                nova = {'id': o.get('idSale'), 'data': (o.get('saleDate') or '')[:10], 'unidade': o.get('idBranch'),
                        'valor': round(sum(i.get('saleValue') or 0 for i in o.get('saleItens') or []), 2)}
        c['vendas'][k] = {'em': agora, 'r': list(r) if r else None, 'nome': nome, 'cods': cods, 'nova': nova}
        feitas += 1
    guarda.gravar('conferencia', c)

    por_id = {str(v['id']): v for v in vendas}
    itens = []
    for k, x in c['vendas'].items():
        if not x.get('r') or k not in por_id:
            continue
        v = por_id[k]
        if x['r'][0] == 'semRecebimento' and not v.get('valor'):
            continue  # venda a R$ 0 (permuta, cortesia): não tem mesmo o que receber
        nova = x.get('nova')
        if nova:
            d = nova['data']
            conta = str(nova['id']) in por_id
            motivo = (f"Cliente certo no EVO: venda {nova['id']} ({d[8:10]}/{d[5:7]}) paga. " +
                      ('A antiga ainda conta no ranking junto com a nova (em dobro).' if conta
                       else 'A antiga ainda conta no ranking no lugar da nova.'))
            it = _item(v, 'refeita', motivo)
            it['refeitaEm'], it['emDobro'] = nova['id'], conta
            itens.append(it)
        else:
            itens.append(_item(v, x['r'][0], x['r'][1] + '. Cliente procurado pelo código e pelo nome completo em todas as unidades: sem outra venda paga'))
    com_problema = {str(i['id']) for i in itens}
    for b, a in duplicadas(vendas):
        if str(a['id']) in com_problema or str(b['id']) in com_problema:
            continue  # a outra já aparece como apagada/refeita
        itens.append(_item(b, 'duplicada', f"Possível duplicada da venda {a['id']} (mesmo cliente, valor e horário)"))
    itens.sort(key=lambda i: (i['operador'], i['quando']))
    apontadas = {str(i['id']) for i in itens}
    # as que bateram com o EVO também vão (pedido de 01/12/2026: ver a lista conferida, não só as divergências)
    ok = sorted((_item(v, 'ok', 'Paga no EVO') for k, v in por_id.items()
                 if k in c['vendas'] and k not in apontadas and not c['vendas'][k].get('r')),
                key=lambda i: i['quando'], reverse=True)
    return {'em': datetime.now().astimezone().isoformat(timespec='seconds'), 'dias': DIAS, 'desde': desde.isoformat(),
            'conferidas': sum(1 for k in ids if k in c['vendas']), 'total': len(ids), 'itens': itens, 'ok': ok}


def _item(v, tipo, motivo):
    return {'id': v['id'], 'operador': v.get('operador') or '', 'cliente': v.get('cliente') or '',
            'valor': v.get('valor') or 0, 'quando': (v.get('quando') or '')[:16], 'plano': v.get('plano') or '',
            'unidade': v.get('unidade') or '', 'tipo': tipo, 'motivo': motivo}
