"""Calcula o top 10 doadores do mês da loja da Pokémania e grava top.json.

O arquivo publicado tem só nicks e porcentagens. Nenhum valor em dinheiro sai daqui: a soma de cada jogador fica na
memória deste script e vira "quantos por cento do caminho até a posição de cima".

    CENTRALCART_API_KEY=cc_sk_... python gerar.py [saida.json]

A chave precisa só da permissão de leitura de pedidos. Sem a chave o script avisa e sai sem erro (não publica nada).

Cada nick conta só os pedidos feitos nele, igual à lista de clientes e ao widget "Doadores do mês" da CentralCart. Não
junta nicks por e-mail, CPF ou nome: um jogador comprando para outro fazia dois virarem um (2026-12-19).

Virada do mês: a contagem fecha à meia-noite (vale a data do pagamento). Nos primeiros dias do mês novo (config
"vencedores_dias") o top.json leva também o pódio do mês que acabou, e o resultado fechado fica em
resultado-AAAA-MM.json, ao lado do top.json, gravado uma vez e nunca mais mudado.
"""
import datetime
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
import zoneinfo

API = os.environ.get('CENTRALCART_API', 'https://api.centralcart.io/v1')
FUSO = zoneinfo.ZoneInfo('America/Sao_Paulo')
AQUI = os.path.dirname(os.path.abspath(__file__))
MESES = ['janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto', 'setembro', 'outubro', 'novembro', 'dezembro']
QUANTOS = 10
# sem um User-Agent próprio a CentralCart (Cloudflare) recusa com o erro 1010, que barra o padrão do Python
AGENTE = 'top-doadores/1.0 (+https://github.com/pokemaniabrasil/top-doadores)'
MAX_PAGINAS = 500  # 100 mil pedidos no mês: trava de segurança contra laço infinito
VENCEDORES_DIAS = 7  # padrão; o config.json pode trocar ("vencedores_dias")
FECHAR_DEPOIS = datetime.timedelta(minutes=15)  # folga depois da meia-noite antes de gravar o resultado fechado


def config():
    try:
        with open(os.path.join(AQUI, 'config.json'), encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def data_de(texto):
    """Data da API -> datetime com fuso. Sem fuso no texto, vale UTC."""
    if not texto:
        return None
    try:
        d = datetime.datetime.fromisoformat(str(texto).replace('Z', '+00:00'))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=datetime.timezone.utc)


def _get(chave, caminho):
    req = urllib.request.Request(API + caminho, headers={'Authorization': 'Bearer ' + chave, 'Accept': 'application/json', 'User-Agent': AGENTE})
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.load(r)


def pedidos(chave, de, ate):
    """Pedidos aprovados criados entre as duas datas (AAAA-MM-DD), página por página."""
    cursor = ''
    for _ in range(MAX_PAGINAS):
        q = urllib.parse.urlencode({'page_cursor': cursor, 'page_size': 200, 'from': de, 'to': ate, 'status': 'APPROVED'})
        d = _get(chave, '/app/order?' + q)
        itens = d.get('data') or []
        yield from itens
        cursor = d.get('next_cursor') or (d.get('meta') or {}).get('next_cursor') or ''
        if not cursor or not itens:
            return
    raise SystemExit('pedidos demais: passou de %d páginas' % MAX_PAGINAS)


def ranking(lista, inicio, fim, excluir=()):
    """lista de pedidos -> [(nick, total)] do maior para o menor, só do que foi pago dentro do mês."""
    excluir = {n.strip().lower() for n in excluir}
    nicks = {}
    for p in lista:
        if (p.get('status') or 'APPROVED') != 'APPROVED':
            continue
        nick = str(p.get('client_identifier') or '').strip()
        if not nick or nick.lower() in excluir:
            continue
        quando = data_de(p.get('paid_at')) or data_de(p.get('created_at'))
        if quando is not None and not (inicio <= quando < fim):
            continue
        try:
            valor = float(p.get('price') or 0)
        except (TypeError, ValueError):
            continue
        if valor <= 0:
            continue
        n = nicks.setdefault(nick.lower(), {'nome': nick, 'total': 0.0, 'quando': None})
        n['total'] += valor
        marca = quando or datetime.datetime.min.replace(tzinfo=datetime.timezone.utc)
        if n['quando'] is None or marca > n['quando']:
            n['quando'] = marca
            n['nome'] = nick  # grafia do pedido mais recente
    return sorted(((n['nome'], n['total']) for n in nicks.values()), key=lambda x: (-x[1], x[0].lower()))


def publico(rank, agora, inicio, fim):
    """O que vai para o site: posição, nick e a porcentagem do caminho até a posição de cima (o líder fica com 100)."""
    top = []
    for i, (nick, valor) in enumerate(rank[:QUANTOS]):
        if i == 0:
            pct = 100
        else:
            pct = min(99, int(100 * valor / rank[i - 1][1]))  # nunca 100: quem empatou ainda não passou
        top.append({'pos': i + 1, 'nick': nick, 'pct': pct})
    return {
        'mes': inicio.strftime('%Y-%m'),
        'mes_nome': MESES[inicio.month - 1],
        'resultado_em': fim.isoformat(),  # os top doadores são declarados na virada do mês, à meia-noite
        'mudou_em': agora.isoformat(timespec='seconds'),
        'top': top,
    }


def mes_de(agora):
    inicio = agora.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    fim = (inicio + datetime.timedelta(days=32)).replace(day=1)
    return inicio, fim


def mes_anterior(inicio):
    return mes_de(inicio - datetime.timedelta(days=1))


def ler_json(caminho):
    try:
        with open(caminho, encoding='utf-8') as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return None


def gravar_json(caminho, dados):
    with open(caminho, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(dados, f, ensure_ascii=False, indent=1)
        f.write('\n')


def main():
    saida = sys.argv[1] if len(sys.argv) > 1 else os.path.join(AQUI, 'top.json')
    chave = os.environ.get('CENTRALCART_API_KEY', '').strip()
    if not chave:
        print('sem CENTRALCART_API_KEY: nada foi gerado')
        return 0
    cfg = config()
    excluir = cfg.get('excluir', [])
    agora = datetime.datetime.now(FUSO)
    if os.environ.get('TOP_AGORA'):  # só para o teste.py simular a virada do mês
        agora = datetime.datetime.fromisoformat(os.environ['TOP_AGORA']).astimezone(FUSO)
    inicio, fim = mes_de(agora)
    ant_inicio, ant_fim = mes_anterior(inicio)
    dias = int(cfg.get('vencedores_dias', VENCEDORES_DIAS))
    mostrar_ate = inicio + datetime.timedelta(days=dias)
    caminho_resultado = os.path.join(os.path.dirname(os.path.abspath(saida)), 'resultado-%s.json' % ant_inicio.strftime('%Y-%m'))
    resultado = ler_json(caminho_resultado) if agora < mostrar_ate else None
    precisa_anterior = agora < mostrar_ate and resultado is None

    # a API filtra pela criação do pedido; o que vale aqui é o pagamento. Uns dias de folga antes cobrem o pedido
    # criado no fim do mês anterior e pago neste.
    de = ((ant_inicio if precisa_anterior else inicio) - datetime.timedelta(days=4)).strftime('%Y-%m-%d')
    ate = (agora + datetime.timedelta(days=1)).strftime('%Y-%m-%d')
    try:
        lista = list(pedidos(chave, de, ate))
    except urllib.error.HTTPError as e:
        print('a CentralCart respondeu %s: %s' % (e.code, e.read()[:200].decode('utf-8', 'replace')))
        return 1
    novo = publico(ranking(lista, inicio, fim, excluir), agora, inicio, fim)

    if precisa_anterior:
        resultado = publico(ranking(lista, ant_inicio, ant_fim, excluir), agora, ant_inicio, ant_fim)
        if agora >= ant_fim + FECHAR_DEPOIS:
            resultado['fechado_em'] = resultado.pop('mudou_em')
            gravar_json(caminho_resultado, resultado)
            print('resultado fechado de %s gravado: %d no ranking' % (resultado['mes'], len(resultado['top'])))
    if resultado is not None and resultado.get('top'):
        novo['vencedores'] = {
            'mes': resultado['mes'],
            'mes_nome': resultado['mes_nome'],
            'mostrar_ate': mostrar_ate.isoformat(),
            'top': resultado['top'][:3],
        }

    velho = ler_json(saida) or {}
    if all(velho.get(c) == novo.get(c) for c in ('mes', 'top', 'vencedores')):
        print('sem mudança: %d no ranking' % len(novo['top']))
        return 0
    gravar_json(saida, novo)
    print('gravado: %d no ranking de %s' % (len(novo['top']), novo['mes']))
    return 0


if __name__ == '__main__':
    sys.exit(main())
