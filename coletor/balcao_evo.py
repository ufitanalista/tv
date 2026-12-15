"""Contratos e vouchers do EVO para o Balcão.

Lê, para cada unidade, os contratos ativos (código, nome, preço, matrícula, promoção) e os vouchers válidos,
e grava um arquivo temporário (fora do site) que o passo ferramentas/ajustar_balcao.js usa para refazer os
planos do Balcão com o que está no EVO agora. Assim o link do Balcão não abre contrato trocado nem voucher vencido.

Muda pouco: busca a cada 30 min (guarda 'balcao_evo') e, se o EVO falhar, usa a última leitura.
"""
import json
import os
import time

ARQ = os.environ.get('BALCAO_EVO', '/tmp/balcao-evo.json')
VALE = 1800


def _contrato(m):
    return {
        'id': m.get('idMembership'),
        'nome': (m.get('nameMembership') or '').strip(),
        'valor': m.get('value'),
        'duracao': m.get('duration') or 0,
        'parcelas': m.get('maxAmountInstallments') or None,
        'matricula': (m.get('additionalService') or {}).get('value'),
        'promo': ({'valor': m['valuePromotionalPeriod'], 'meses': m['monthsPromotionalPeriod']}
                  if (m.get('valuePromotionalPeriod') or 0) > 0 and (m.get('monthsPromotionalPeriod') or 0) > 0 else None),
    }


def _voucher(v):
    d = v.get('monthyDiscount') or {}
    return {
        'codigo': (v.get('nameVoucher') or '').strip(),
        'ids': v.get('idMemberships') or [],
        'tipo': d.get('typeDiscountMembership'),
        'valor': d.get('value'),
        'expira': (v.get('expirationDate') or '')[:10],
    }


def ler_unidade(get, id_branch):
    contratos, skip = [], 0
    while True:
        d = get(f'/api/v3/membership?idBranch={id_branch}&take=50&skip={skip}') or {}
        lista = d.get('list') or d.get('lista') or []
        contratos += [_contrato(m) for m in lista if not m.get('inactive')]
        if len(lista) < 50:
            break
        skip += 50
        time.sleep(0.25)
    vouchers = [_voucher(v) for v in (get(f'/api/v1/voucher?idBranch={id_branch}&valid=true') or [])]
    return {'contratos': contratos, 'vouchers': vouchers}


def atualizar(get, guarda, ids_unidades):
    g = guarda.ler('balcao_evo') or {}
    if not g.get('dados') or time.time() - g.get('em', 0) > VALE:
        dados, falhas = dict(g.get('dados') or {}), 0
        for i in ids_unidades:
            try:
                dados[str(i)] = ler_unidade(get, i)
            except Exception as e:  # mantém a leitura anterior dessa unidade
                falhas += 1
                print(f'balcão/EVO: unidade {i} indisponível:', str(e)[:120])
            time.sleep(0.25)
        g = {'em': time.time(), 'dados': dados}
        guarda.gravar('balcao_evo', g)
        print(f'balcão/EVO: contratos e vouchers lidos de {len(dados)} unidades ({falhas} falhas)')
    with open(ARQ, 'w', encoding='utf-8') as f:
        json.dump(g['dados'], f, ensure_ascii=False)
    return len(g['dados'])
