"""Um ciclo de coleta na nuvem (GitHub Actions), no lugar do servidor.py do PC.

O workflow abre as listas e o estado (criptografados) nas pastas UFIT_CONFIG e UFIT_ESTADO, grava as
credenciais em UFIT_CREDENCIAIS e roda:  python rodar_nuvem.py <pasta_saida>
Saída: <pasta_saida>/dados.json (TVs) e, de hora em hora, <pasta_saida>/conv.json (convênios) e fin.json (Painel de Vendas do financeiro).
O log é público: só contagens, nunca nomes de clientes.
"""
import json, os, sys, time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import coletor_core  # noqa: E402
import coletor_convenios  # noqa: E402
import coletor_financeiro  # noqa: E402
import coletor_gestao  # noqa: E402
import comissao_ops  # noqa: E402
import conferencia  # noqa: E402
import relatorio_vendas  # noqa: E402

INTERVALO_CONVENIOS = 55 * 60


def repetir(dados):
    """repetir_vendas.csv (id_venda;ate): até a hora `ate`, a venda volta ao topo como "repete-<id>" e a TV 2 comemora de novo.
    Não soma no ranking (só entra em ultimasVendas)."""
    try:
        linhas = coletor_core.ler_csv('repetir_vendas.csv')
    except OSError:
        return
    agora = datetime.now().astimezone()
    por_id = {str(v['id']): v for v in dados.get('vendasRecentes', [])}
    novas = []
    for l in linhas:
        i, ate = (l.get('id_venda') or '').strip(), (l.get('ate') or '').strip()
        if i in por_id and ate and datetime.fromisoformat(ate) > agora:
            novas.append(dict(por_id[i], id='repete-' + i))
    if novas:
        novas.sort(key=lambda v: v['quando'], reverse=True)  # a TV comemora da mais antiga para a mais nova
        dados['ultimasVendas'] = novas + dados['ultimasVendas']
        print('repetindo', len(novas), 'venda(s)', flush=True)
    # TV 2 nova (18/11/2026): pedidos de repetição vão em dados['repetir']; cada TV toca uma vez cada `chave`.
    # id_venda = número da venda no EVO, ou "equipe" para o "Parabéns, equipe!".
    rep = []
    for l in linhas:
        i, ate = (l.get('id_venda') or '').strip(), (l.get('ate') or '').strip()
        if not i or not ate or datetime.fromisoformat(ate) <= agora:
            continue
        if i.lower() == 'equipe':
            rep.append({'chave': 'equipe|' + ate, 'tipo': 'equipe'})
        elif i in por_id:
            rep.append({'chave': i + '|' + ate, 'tipo': 'venda', 'venda': por_id[i]})
    if rep:
        dados['repetir'] = rep
        print('pedidos de repetição:', len(rep), flush=True)


def main(saida):
    os.makedirs(saida, exist_ok=True)
    guarda = coletor_core.GuardaArquivo()
    cred_evo, cred_gv = coletor_core.credenciais()

    # TV das unidades: preços e vouchers mudam pouco; reaproveita a leitura dos últimos 30 min
    u = guarda.ler('unidades') or {}
    if u.get('dados'):
        coletor_core._unidades.update(em=u.get('em', 0), dados=u['dados'])
    dados = coletor_core.coletar(cred_evo, cred_gv, guarda)
    guarda.gravar('unidades', coletor_core._unidades)
    repetir(dados)
    # vendas para comissão (aba Período da TV 2): arquivo à parte, criptografado com a chave do DP
    dp = dados.pop('_dp', None)
    saidas_painel = dados.pop('_saidas', None)  # só o Painel do Gestor vê
    sem_dono = dados.pop('_semDono', None)  # idem (vendas sem comissionado, 16/12/2026)
    if dp:
        with open(os.path.join(saida, 'dp.json'), 'w', encoding='utf-8') as f:
            json.dump(dp, f, ensure_ascii=False)
        print('DP ok —', len(dp['historicoVendas']), 'vendas,', len(dp['discador']), 'dias de discador', flush=True)
    with open(os.path.join(saida, 'dados.json'), 'w', encoding='utf-8') as f:
        json.dump(dados, f, ensure_ascii=False)
    print('TVs ok —', coletor_core.resumo(dados), flush=True)
    convenios(saida, guarda, cred_evo)
    financeiro(saida, guarda, cred_evo)
    gestao_e_comissao(saida, guarda, cred_gv, dados, dp, cred_evo, saidas_painel, sem_dono)
    relatorio(saida, guarda, cred_evo, dp)


def relatorio(saida, guarda, cred_evo, dp):
    """Relatório de vendas (relvendas.json → relvendas.enc, senha do DP/gestor). Erro aqui nunca derruba as TVs."""
    if not dp:
        return
    try:
        get = lambda caminho: coletor_core.http_json(cred_evo['baseUrl'] + caminho, cred_evo['headers'])
        r = relatorio_vendas.montar(get, guarda, dp.get('historicoVendas') or [], dp.get('atualizadoEm'), dp)
        with open(os.path.join(saida, 'relvendas.json'), 'w', encoding='utf-8') as f:
            json.dump(r, f, ensure_ascii=False)
        print('relatório de vendas ok —', len(r['vendas']), 'vendas,', r['faltam'], 'ainda sem detalhe do EVO', flush=True)
    except Exception as e:
        print('ERRO no relatório de vendas:', type(e).__name__, str(e)[:200], flush=True)


def gestao_e_comissao(saida, guarda, cred_gv, dados, dp, cred_evo=None, saidas_painel=None, sem_dono=None):
    """Painel da Gestão (gestao.json → gestao.enc, senha da gestão) e "Minha comissão" de cada consultor
    (ops/op-xxxx.json → .enc, cada um com a senha do consultor). Erro aqui nunca derruba as TVs."""
    hoje = datetime.now(coletor_core.BRT).date()
    os.makedirs(saida, exist_ok=True)
    atendimento = {}
    try:
        g = coletor_gestao.coletar(coletor_core.GoVoice(cred_gv, guarda), guarda, (dp or {}).get('discador'))
        g['vendas'] = {}
        if dp:
            for nome in g['operadores']:
                c = comissao_ops.minha_comissao(dp, nome, hoje, dados['atualizadoEm'])
                mes = c['periodos'][0]
                g['vendas'][nome] = {'hoje': c['hoje'], 'mes': {k: mes.get(k) for k in ('vendas', 'comissao', 'diasTrabalhados', 'diasNaFaixa', 'projecao')}}
        # Painel do Gestor: vendas pagas por dia e vendedor (pela data do pagamento), para a pesquisa por período
        # da aba Ligações (conversão) e o Resumo. {dia: {vendedor: [qtd, valor]}}
        if dp:
            vd = {}
            for v in dp.get('historicoVendas') or []:
                d = (v.get('quando') or '')[:10]
                if d >= coletor_gestao.LIGACOES_DESDE:
                    x = vd.setdefault(d, {}).setdefault(v.get('operador') or '?', [0, 0.0])
                    x[0] += 1
                    x[1] = round(x[1] + (v.get('valor') or 0), 2)
            g['vendasDias'] = vd
        # Painel do Gestor: vendas pagas dos últimos 7 dias conferidas de novo no EVO (só aponta; não tira do ranking)
        if dp and cred_evo:
            try:
                gn = coletor_core.ganhas()  # dadas como pagas à mão (vendas_ganhas.csv): não são divergência
                pagas = [v for v in dp.get('historicoVendas') or [] if v['id'] not in gn]  # conferencia usa só os últimos 7 dias
                get = lambda caminho: coletor_core.http_json(cred_evo['baseUrl'] + caminho, cred_evo['headers'])
                g['conferencia'] = conferencia.conferir(get, guarda, pagas)
                print('conferência ok —', g['conferencia']['conferidas'], 'de', g['conferencia']['total'], 'conferidas,',
                      len(g['conferencia']['itens']), 'apontadas', flush=True)
            except Exception as e:
                g['erros'].append('Conferência com o EVO falhou: ' + type(e).__name__)
                print('ERRO na conferência:', type(e).__name__, str(e)[:200], flush=True)
        if saidas_painel is not None:
            g['saidas'] = saidas_painel
            print('saídas do painel ok —', len(saidas_painel['itens']), 'nos últimos 30 dias,', saidas_painel['registradas'], 'vendas acompanhadas', flush=True)
        if sem_dono is not None:
            g['semDono'] = sem_dono
            print('vendas sem comissionado ok —', len(sem_dono['itens']), 'nos últimos', sem_dono['dias'], 'dias,',
                  sum(1 for i in sem_dono['itens'] if i.get('pista')), 'com pista do time', flush=True)
        with open(os.path.join(saida, 'gestao.json'), 'w', encoding='utf-8') as f:
            json.dump(g, f, ensure_ascii=False)
        atendimento = coletor_gestao.para_consultor(g)
        print('gestão ok —', len(g['avisos']), 'avisos', ('; ' + ' | '.join(g['erros'])) if g['erros'] else '', flush=True)
    except Exception as e:
        print('ERRO na gestão:', type(e).__name__, str(e)[:200], flush=True)
    try:
        p = os.path.join(coletor_core.PASTA, 'chaves_operadores.json')
        if dp and os.path.exists(p):
            with open(p, encoding='utf-8') as f:
                chaves = json.load(f)
            n = comissao_ops.gravar_todos(dp, chaves, os.path.join(saida, 'ops'), hoje, dados['atualizadoEm'], atendimento)
            print('minha comissão ok —', n, 'consultores', flush=True)
            # 16/12/2026: Balcão sem senha — desempenho aberto (vendas, faturamento, conversas), SEM comissão em R$,
            # e do cliente só o primeiro nome. Vai para public/balcao-desempenho.json.
            aberto = []
            for nome in chaves:
                c = comissao_ops.para_balcao(comissao_ops.minha_comissao(dp, nome, hoje, dados['atualizadoEm'], (atendimento or {}).get(nome)))
                for per in c['periodos']:
                    for v in per.get('listaVendas') or []:
                        v['cliente'] = ((v.get('cliente') or '').strip().split(' ') or [''])[0].title()
                aberto.append(c)
            with open(os.path.join(saida, 'balcao-desempenho.json'), 'w', encoding='utf-8') as f:
                json.dump(aberto, f, ensure_ascii=False)
            print('desempenho aberto do Balcão ok —', len(aberto), 'consultores', flush=True)
    except Exception as e:
        print('ERRO na comissão dos consultores:', type(e).__name__, str(e)[:200], flush=True)


def financeiro(saida, guarda, cred_evo):
    """Painel de Vendas do financeiro (fin.json → fin.enc, senha do financeiro). Erro aqui nunca derruba as TVs."""
    try:
        fin = coletor_financeiro.coletar(cred_evo, guarda, lambda m: print(m, flush=True))
        if fin:
            with open(os.path.join(saida, 'fin.json'), 'w', encoding='utf-8') as f:
                json.dump(fin, f, ensure_ascii=False)
            print('financeiro ok —', coletor_financeiro.resumo(fin), flush=True)
    except Exception as e:
        print('ERRO no financeiro:', type(e).__name__, str(e)[:200], flush=True)


def convenios(saida, guarda, cred_evo):
    c = guarda.ler('conv_em') or {}
    if time.time() - c.get('em', 0) >= INTERVALO_CONVENIOS:
        try:
            conv = coletor_convenios.coletar(cred_evo, guarda, lambda m: print(m, flush=True))
            with open(os.path.join(saida, 'conv.json'), 'w', encoding='utf-8') as f:
                json.dump(conv, f, ensure_ascii=False)
            guarda.gravar('conv_em', {'em': time.time()})
            print('convênios ok —', coletor_convenios.resumo(conv), flush=True)
        except Exception as e:  # não derruba as TVs
            print('ERRO nos convênios:', type(e).__name__, str(e)[:200], flush=True)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main(sys.argv[1])
