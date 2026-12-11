"""Vendas que saíram do painel (Painel do Gestor, aba "Saíram do painel") — pedido de 11/12/2026.

Problema: na unidade, alguém apagava a venda (ou o link) do consultor da central e lançava outra no próprio nome
(ex.: Marilene, Bombinhas, 4 vendas apagadas em 10/12 e refeitas por outra pessoa). O EVO guarda quem apagou,
mas não de quem era a venda. Então o painel guarda, a cada coleta, toda venda do time que já mostrou (paga ou link)
e, quando uma delas some, aponta:
  - de quem era (consultor), cliente, unidade, plano, valor, quando foi lançada;
  - o que houve: apagada no EVO, ou passou para outra pessoa (vendedor/comissionado trocado);
  - o que existe agora para o mesmo cliente: venda nova, quem lançou, se está paga.

Só aponta; não mexe em ranking nem comissão. Erro aqui nunca derruba as TVs (quem chama trata a exceção).

Como acha:
  1) a cada coleta: venda registrada que não está mais na lista do painel (some na hora quando é de hoje);
  2) a cada REVER_MIN minutos: lê de novo no EVO todas as vendas dos últimos DIAS dias (todas as unidades e
     atendentes) e confere cada venda registrada desses dias: sumiu/apagada, ou o crédito mudou de pessoa.
     Isso pega também a venda paga de dia já fechado (que o cache do painel não relê).
"""
import time
import unicodedata
import urllib.error
from datetime import datetime, timedelta

from conferencia import _VendasEVO, _cliente, _norm, _paga

DIAS = 7            # janela da conferência profunda (a mesma dos links da TV 1)
REVER_MIN = 30      # de quanto em quanto tempo relê os dias no EVO
GUARDA_DIAS = 35    # quanto tempo uma venda fica registrada
MOSTRA_DIAS = 30    # quanto tempo uma saída fica na lista do gestor


def _quem(s):
    return s.get('idCommissionedEmployee') or s.get('idEmployeeSale')


def _dia(v):
    return (v.get('venda') or v.get('quando') or '')[:10]


def _nome_func(s, campo_id):
    """Tenta achar o nome do colaborador na própria venda do EVO (os campos variam)."""
    for k in ('employeeSale', 'commissionedEmployee', 'employee'):
        e = s.get(k)
        if isinstance(e, dict) and (e.get('name') or e.get('firstName')):
            if not campo_id or e.get('idEmployee') in (None, campo_id):
                return (e.get('name') or ' '.join(filter(None, [e.get('firstName'), e.get('lastName')]))).strip()
    for k in ('nameEmployeeSale', 'employeeSaleName', 'nameCommissionedEmployee', 'commissionedEmployeeName'):
        if s.get(k):
            return str(s[k]).strip()
    return ''


def _funcionarios(get, r, agora):
    """{idEmployee: nome} de todos os colaboradores (para dizer quem lançou a venda nova). Relido 1x por dia."""
    f = r.get('func') or {}
    if f.get('nomes') and agora - f.get('em', 0) < 86400:
        return {int(k): v for k, v in f['nomes'].items()}
    nomes = {}
    try:
        skip = 0
        while skip < 5000:
            p = get(f'/api/v1/employees?take=50&skip={skip}') or []
            for e in p:
                i = e.get('idEmployee')
                n = (e.get('name') or ' '.join(filter(None, [e.get('firstName'), e.get('lastName')]))).strip()
                if i and n:
                    nomes[int(i)] = n
            if len(p) < 50:
                break
            skip += len(p)
            time.sleep(0.2)
    except Exception as e:  # sem a lista, a tela mostra "colaborador <id>"
        print('saídas do painel: lista de colaboradores indisponível:', type(e).__name__, str(e)[:100])
    r['func'] = {'em': agora, 'nomes': {str(k): v for k, v in nomes.items()}}
    return nomes


def atualizar(get, guarda, todas, nome_por_id, unidades, ajustes, agora=None):
    """todas: vendas do painel (formato de coletor_core.resumir, já com o idEmployee dos ajustes).
    Devolve {'em', 'itens': [...], 'registradas'} para o Painel do Gestor."""
    agora = agora or time.time()
    hoje = datetime.now().date()
    r = guarda.ler('saidas') or {}
    if r.get('regra') != 'v1':
        r = {'regra': 'v1', 'vistas': {}, 'itens': [], 'rev': 0, 'func': {}}
    vistas, itens = r['vistas'], r['itens']
    func = None  # nomes dos colaboradores: só busca se aparecer uma saída
    ja = {str(i['id']) for i in itens}
    corte = (hoje - timedelta(days=GUARDA_DIAS)).isoformat()

    atual = {str(v['id']): v for v in todas}
    # 1) registra/atualiza o que o painel mostra agora
    for k, v in atual.items():
        if _dia(v) < corte:
            continue
        x = vistas.get(k, {})
        x.update(id=v['id'], idEmployee=v['idEmployee'], cliente=v.get('cliente', ''), idBranch=v.get('idBranch'),
                 valor=v.get('valor'), plano=v.get('plano'), venda=v.get('venda'), quando=v.get('quando'), cods=v.get('cods') or x.get('cods') or [],
                 pago=bool(v.get('pago')), visto=agora)
        x.setdefault('desde', agora)
        vistas[k] = x
    for k in [k for k, x in vistas.items() if _dia(x) < corte]:
        del vistas[k]

    suspeitas = {k for k in vistas if k not in atual and k not in ja}  # sumiram da lista do painel

    # 2) conferência profunda no EVO (dias recentes), de REVER_MIN em REVER_MIN minutos ou quando algo sumiu
    evo = _VendasEVO(get)
    desde_rev = (hoje - timedelta(days=DIAS - 1)).isoformat()
    novos = []  # (k, motivo, s_atual|None)
    if suspeitas or agora - r.get('rev', 0) >= REVER_MIN * 60:
        lidas = {}
        dia = hoje - timedelta(days=DIAS - 1)
        try:
            while dia <= hoje:
                for s in evo.do_dia(dia.isoformat()):
                    lidas[str(s.get('idSale'))] = s
                dia += timedelta(days=1)
            r['rev'] = agora
        except Exception as e:  # EVO instável: tenta na próxima coleta
            print('saídas do painel: não consegui reler os dias no EVO:', type(e).__name__, str(e)[:120])
            lidas = None
        for k, x in list(vistas.items()):
            if k in ja or int(k) in ajustes:
                continue
            if lidas is not None and _dia(x) >= desde_rev:
                s = lidas.get(k)
                if s is None or s.get('removed') or s.get('removalDate'):
                    novos.append((k, 'apagada', None))
                elif _quem(s) and _quem(s) != x['idEmployee']:
                    novos.append((k, 'trocou', s))
                continue
            if k in suspeitas:  # dia mais antigo: confere a venda sozinha
                try:
                    s = get(f'/api/v2/sales/{k}?showReceivables=true') or {}
                except urllib.error.HTTPError as e:
                    corpo = e.read().decode('utf-8', 'replace').lower()
                    if e.code in (400, 404) and 'not found' in corpo:
                        novos.append((k, 'apagada', None))
                    continue
                except Exception:
                    continue
                if s.get('removed') or s.get('removalDate'):
                    novos.append((k, 'apagada', None))
                elif _quem(s) and _quem(s) != x['idEmployee']:
                    novos.append((k, 'trocou', s))

    # 3) para cada saída nova: o que existe agora para o mesmo cliente
    if novos:
        func = _funcionarios(get, r, agora)

    def nome(q, venda):
        return nome_por_id.get(q) or (func or {}).get(q) or _nome_func(venda, q) or (f'colaborador {q}' if q else 'site')

    for k, motivo, s in novos:
        x = vistas[k]
        nova = None
        try:
            base = datetime.fromisoformat(_dia(x)).date() - timedelta(days=1)
            alvo = _norm(x.get('cliente'))
            curto = ' '.join(alvo.split()[:1] + alvo.split()[-1:]) if len(alvo.split()) > 1 else alvo
            cods = set(x.get('cods') or [])
            achadas, dia = [], base
            while dia <= hoje:
                for o in evo.do_dia(dia.isoformat()):
                    if str(o.get('idSale')) == k or o.get('removed') or o.get('removalDate'):
                        continue
                    n, c = _cliente(o)
                    nn = n.split()
                    if (cods and cods & set(c)) or (alvo and (n == alvo or ' '.join(nn[:1] + nn[-1:]) == curto)):
                        achadas.append(o)
                dia += timedelta(days=1)
            if achadas:
                o = max(achadas, key=lambda o: o.get('saleDate') or '')
                q = _quem(o)
                nova = {'id': o.get('idSale'), 'data': (o.get('saleDate') or '')[:16], 'idEmployee': q,
                        'quem': nome(q, o),
                        'doTime': q in nome_por_id, 'pago': _paga(o),
                        'unidade': unidades.get(o.get('idBranch'), ''),
                        'valor': round(sum(i.get('saleValue') or 0 for i in o.get('saleItens') or []), 2)}
        except Exception as e:
            print('saídas do painel: cliente da venda', k, 'não procurado:', type(e).__name__, str(e)[:100])
        para = None
        if motivo == 'trocou' and s is not None:
            q = _quem(s)
            para = nome(q, s)
        itens.append({
            'id': x['id'], 'operador': nome_por_id.get(x['idEmployee'], f"Consultor {x['idEmployee']}"),
            'cliente': x.get('cliente', ''), 'unidade': unidades.get(x.get('idBranch'), ''), 'plano': x.get('plano'),
            'valor': x.get('valor'), 'venda': x.get('venda'), 'pago': x.get('pago'), 'quando': x.get('quando'),
            'motivo': motivo, 'para': para, 'nova': nova,
            'saiuEm': datetime.fromtimestamp(agora).astimezone().isoformat(timespec='seconds'),
        })
        ja.add(k)
        print('saiu do painel:', k, motivo, x.get('cliente'), '→', (nova or {}).get('quem') or para or '-', flush=True)

    lim = (hoje - timedelta(days=MOSTRA_DIAS)).isoformat()
    r['itens'] = [i for i in itens if (i.get('saiuEm') or '')[:10] >= lim]
    guarda.gravar('saidas', r)
    return {'em': datetime.fromtimestamp(agora).astimezone().isoformat(timespec='seconds'),
            'registradas': len(vistas), 'dias': DIAS,
            'itens': sorted(r['itens'], key=lambda i: i.get('saiuEm') or '', reverse=True)}
