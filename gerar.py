"""Calcula o top 10 doadores do mês da loja da Pokémania e grava top.json.

O arquivo publicado tem só nicks e porcentagens. Nenhum valor em dinheiro sai daqui: a soma de cada jogador fica na
memória deste script e vira "quantos por cento do caminho até a posição de cima".

    CENTRALCART_API_KEY=cc_sk_... python gerar.py [saida.json]

A chave precisa só da permissão de leitura de pedidos. Sem a chave o script avisa e sai sem erro (não publica nada).

Mesma pessoa com mais de um nick (trocou o nick da conta original, comprou com outro nome): os nicks que usaram o mesmo
e-mail ou o mesmo CPF viram um jogador só, que aparece com o nick que mais gastou. CPF e e-mail ficam só na memória
desta rodada: nunca vão para arquivo, para o log (o repositório é público) nem para o top.json.

Virada do mês: a contagem fecha à meia-noite (vale a data do pagamento). Nos primeiros dias do mês novo (config
"vencedores_dias") o top.json leva também o pódio do mês que acabou, e o resultado fechado fica em
resultado-AAAA-MM.json, ao lado do top.json, gravado uma vez e nunca mais mudado.
"""
import datetime
import json
import os
import re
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
# O CPF só vem no detalhe de cada pedido (uma chamada por pedido; a API aceita 120 leituras por minuto em cada rota).
# Consulta um pedido de cada um dos maiores nicks: é onde uma conta repetida mudaria o ranking.
NICKS_COM_CPF = 40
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


def so_digitos(doc):
    """CPF (ou CNPJ) só com os dígitos; None se não parece um documento de verdade."""
    d = re.sub(r'\D', '', str(doc or ''))
    if len(d) not in (11, 14) or len(set(d)) == 1:
        return None
    return d


class Documentos:
    """Busca o CPF de pedidos pelo detalhe, guardando só nesta rodada. Para de buscar se a API pedir calma (429)."""

    def __init__(self, chave):
        self.chave = chave
        self.cache = {}
        self.consultados = self.com_doc = self.falhas = 0
        self.parado = False

    def __call__(self, pedido_id):
        if pedido_id in self.cache:
            return self.cache[pedido_id]
        if self.parado:
            return None
        doc = None
        try:
            d = _get(self.chave, '/app/order/' + urllib.parse.quote(str(pedido_id), safe=''))
            if isinstance(d.get('data'), dict):
                d = d['data']
            doc = so_digitos(d.get('client_document'))
            self.consultados += 1
            self.com_doc += doc is not None
        except urllib.error.HTTPError as e:
            # só o código vai para o log: o corpo do erro pode trazer dado do pedido
            self.falhas += 1
            if e.code == 429:
                self.parado = True
        except (urllib.error.URLError, TimeoutError, ValueError):
            self.falhas += 1
        self.cache[pedido_id] = doc
        return doc

    def resumo(self):
        return 'CPF: %d pedidos consultados, %d com CPF, %d falhas%s' % (
            self.consultados, self.com_doc, self.falhas, ' (limite da API: parou de consultar)' if self.parado else '')


def nicks_do_mes(lista, inicio, fim, excluir=()):
    """Pedidos aprovados pagos dentro do mês -> {nick minúsculo: dados}. E-mail fica só aqui, na memória."""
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
        k = nick.lower()
        n = nicks.setdefault(k, {'nome': nick, 'total': 0.0, 'quando': None, 'emails': set(), 'pedido': None})
        n['total'] += valor
        email = str(p.get('client_email') or '').strip().lower()
        if '@' in email:
            n['emails'].add(email)
        marca = quando or datetime.datetime.min.replace(tzinfo=datetime.timezone.utc)
        if n['quando'] is None or marca > n['quando']:
            n['quando'] = marca
            n['nome'] = nick  # grafia do pedido mais recente
            n['pedido'] = p.get('internal_id') or p.get('id')
    return nicks


def agrupar(nicks, docs=None, juntar=None, separar=()):
    """Une os nicks da mesma pessoa: mesmo e-mail, mesmo CPF (docs: {nick: cpf}) ou a lista manual "juntar".
    "separar" (listas de nicks) impede que dois nicks da mesma lista caiam no mesmo grupo (ex.: irmãos que pagam com o
    CPF dos pais). Devolve {raiz: [nicks]}."""
    pai = {k: k for k in nicks}

    def raiz(k):
        while pai[k] != k:
            pai[k] = pai[pai[k]]
            k = pai[k]
        return k

    membros = {k: {k} for k in nicks}
    proibido = set()
    for lista in separar or ():
        ks = [str(n).strip().lower() for n in lista]
        proibido.update((a, b) for a in ks for b in ks if a != b)

    def unir(a, b):
        ra, rb = raiz(a), raiz(b)
        if ra == rb:
            return
        if any((x, y) in proibido for x in membros[ra] for y in membros[rb]):
            return
        pai[rb] = ra
        membros[ra] |= membros.pop(rb)

    for novo, antigos in (juntar or {}).items():
        a = str(novo).strip().lower()
        for antigo in antigos if isinstance(antigos, list) else [antigos]:
            b = str(antigo).strip().lower()
            if a in nicks and b in nicks:
                unir(a, b)
    por_chave = {}
    for k in sorted(nicks):  # ordem fixa: o resultado não depende da ordem dos pedidos
        chaves = ['e:' + e for e in sorted(nicks[k]['emails'])]
        if docs and docs.get(k):
            chaves.append('d:' + docs[k])
        for c in chaves:
            if c in por_chave:
                unir(por_chave[c], k)
            else:
                por_chave[c] = k
    grupos = {}
    for k in nicks:
        grupos.setdefault(raiz(k), []).append(k)
    return grupos


def ordenar(nicks, grupos):
    """Grupos -> [(nick, total)] do maior para o menor. O grupo aparece com o nick que mais gastou."""
    rank = []
    for ks in grupos.values():
        total = sum(nicks[k]['total'] for k in ks)
        maior = max(ks, key=lambda k: (nicks[k]['total'], nicks[k]['quando']))
        rank.append((nicks[maior]['nome'], total))
    return sorted(rank, key=lambda x: (-x[1], x[0].lower()))


def ranking(lista, inicio, fim, excluir=(), documento=None, juntar=None, separar=()):
    """lista de pedidos -> [(nick, total)] do maior para o menor, só do que foi pago dentro do mês, com os nicks da
    mesma pessoa juntos. documento(pedido_id) -> CPF ou None; sem ele, junta só por e-mail e pela lista manual."""
    nicks = nicks_do_mes(lista, inicio, fim, excluir)
    docs = {}
    if documento is not None:
        maiores = sorted(nicks, key=lambda k: -nicks[k]['total'])[:NICKS_COM_CPF]
        for k in maiores:
            if nicks[k]['pedido']:
                docs[k] = documento(nicks[k]['pedido'])
    return ordenar(nicks, agrupar(nicks, docs, juntar, separar))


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
    regras = dict(excluir=cfg.get('excluir', []), juntar=cfg.get('juntar', {}), separar=cfg.get('separar', []))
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
    documento = Documentos(chave)
    try:
        lista = list(pedidos(chave, de, ate))
    except urllib.error.HTTPError as e:
        print('a CentralCart respondeu %s: %s' % (e.code, e.read()[:200].decode('utf-8', 'replace')))
        return 1
    novo = publico(ranking(lista, inicio, fim, documento=documento, **regras), agora, inicio, fim)

    if precisa_anterior:
        resultado = publico(ranking(lista, ant_inicio, ant_fim, documento=documento, **regras), agora, ant_inicio, ant_fim)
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
    print(documento.resumo())

    velho = ler_json(saida) or {}
    if all(velho.get(c) == novo.get(c) for c in ('mes', 'top', 'vencedores')):
        print('sem mudança: %d no ranking' % len(novo['top']))
        return 0
    gravar_json(saida, novo)
    print('gravado: %d no ranking de %s' % (len(novo['top']), novo['mes']))
    return 0


if __name__ == '__main__':
    sys.exit(main())
