"""Teste do gerar.py com uma CentralCart de mentira (sem chave de verdade, sem internet).

    python teste.py
"""
import datetime
import http.server
import itertools
import json
import os
import subprocess
import sys
import tempfile
import threading
import urllib.parse

import gerar

# hora fixa no meio do mês, para o teste não depender do dia em que roda (o TOP_AGORA leva ela para o gerar.py)
INICIO, FIM = gerar.mes_de(datetime.datetime.now(gerar.FUSO))
AGORA = INICIO + datetime.timedelta(days=15, hours=12)
IDS = itertools.count(1)
DOCS = {}  # internal_id -> CPF, só o detalhe do pedido entrega


def pedido(nick, valor, quando, status='APPROVED', email=None, cpf=None):
    pid = 'p%d' % next(IDS)
    if cpf:
        DOCS[pid] = cpf
    return {'internal_id': pid, 'client_identifier': nick, 'price': valor, 'status': status, 'client_email': email,
            'paid_at': quando.astimezone(datetime.timezone.utc).isoformat().replace('+00:00', 'Z'), 'created_at': quando.isoformat()}


MEIO = INICIO + datetime.timedelta(days=5, hours=3)
PEDIDOS = (
    [pedido('LIONS', 300, MEIO), pedido('lions', 200, MEIO), pedido('Filipinho', 400, MEIO), pedido('am4ymon', 250, MEIO)]
    + [pedido('Jogador%02d' % i, 10 + i, MEIO) for i in range(1, 12)]
    + [pedido('MesPassado', 9999, INICIO - datetime.timedelta(hours=2)),      # pago antes do mês: fora
       pedido('Estornado', 9999, MEIO, 'CHARGEDBACK'),                         # não aprovado: fora
       pedido('', 50, MEIO), pedido('Zerado', 0, MEIO)]
)
LISTAS, DETALHES = [], []


class Falsa(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        if url.path.startswith('/app/order/'):
            pid = urllib.parse.unquote(url.path.rsplit('/', 1)[1])
            DETALHES.append((self.headers.get('Authorization'), pid))
            p = next((x for x in PEDIDOS if x['internal_id'] == pid), None)
            if p is None:
                return self.responder(404, {'errors': [{'message': 'not found'}]})
            return self.responder(200, dict(p, client_document=DOCS.get(pid)))  # o detalhe não vem embrulhado
        q = urllib.parse.parse_qs(url.query, keep_blank_values=True)
        LISTAS.append((self.headers.get('Authorization'), q))
        ini = int(q['page_cursor'][0] or 0)
        tam = 7  # páginas pequenas, para exercitar o cursor
        fatia = PEDIDOS[ini:ini + tam]
        self.responder(200, {'data': fatia, 'next_cursor': str(ini + tam) if ini + tam < len(PEDIDOS) else None})

    def responder(self, codigo, dados):
        corpo = json.dumps(dados).encode()
        self.send_response(codigo)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(corpo)

    def log_message(self, *a):
        pass


def rodar(env, saida, agora):
    r = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'gerar.py'), saida],
                       env=dict(env, TOP_AGORA=agora.isoformat()), capture_output=True, text=True, encoding='utf-8')
    assert r.returncode == 0, r
    return r.stdout + r.stderr


def teste_mesma_pessoa():
    """Nicks da mesma pessoa (e-mail ou CPF iguais) viram um só, com o nick que mais gastou."""
    t = INICIO + datetime.timedelta(days=3)
    lista = [
        pedido('am4ymon', 300, t + datetime.timedelta(days=2), email='Dono@Mail.com'),  # nick novo, gastou mais
        pedido('NickVelho', 200, t, email='dono@mail.com '),                           # nick antigo, mesmo e-mail
        pedido('Segundo', 450, t, email='seg@mail.com'),
        pedido('Terceiro', 100, t, email='ter@mail.com'),
    ]
    rank = gerar.ranking(lista, INICIO, FIM)
    assert rank[0] == ('am4ymon', 500) and 'NickVelho' not in [n for n, _ in rank], rank
    # pelo CPF: e-mails diferentes, CPF igual (com e sem máscara)
    lista = [
        pedido('NovoNick', 100, t + datetime.timedelta(days=1), email='a@x.com', cpf='123.456.789-09'),
        pedido('VelhoNick', 300, t, email='b@x.com', cpf='12345678909'),
        pedido('Outro', 350, t, email='c@x.com', cpf='98765432100'),
    ]
    doc = lambda pid: gerar.so_digitos(DOCS.get(pid))
    rank = gerar.ranking(lista, INICIO, FIM, documento=doc)
    assert rank == [('VelhoNick', 400), ('Outro', 350)], rank  # aparece o nick que mais gastou
    assert len(gerar.ranking(lista, INICIO, FIM)) == 3  # sem consultar o CPF, ficam separados
    # irmãos que pagam com o CPF dos pais: "separar" mantém os dois
    rank = gerar.ranking(lista, INICIO, FIM, documento=doc, separar=[['novonick', 'VELHONICK']])
    assert len(rank) == 3, rank
    # junção à mão
    rank = gerar.ranking(lista, INICIO, FIM, juntar={'Outro': ['NovoNick']})
    assert rank[0] == ('Outro', 450), rank
    # CPF inválido ou vazio não junta ninguém
    assert gerar.so_digitos('000.000.000-00') is None and gerar.so_digitos(None) is None and gerar.so_digitos('123') is None
    # "separar" vale também quando a ligação é indireta (A-B pelo e-mail, B-C pelo CPF)
    lista = [pedido('A', 10, t, email='m@x.com'), pedido('B', 20, t, email='m@x.com', cpf='11122233344'),
             pedido('C', 30, t, email='z@x.com', cpf='11122233344')]
    assert len(gerar.ranking(lista, INICIO, FIM, documento=doc, separar=[['A', 'C']])) == 2
    assert len(gerar.ranking(lista, INICIO, FIM, documento=doc)) == 1


def teste_virada(env, pasta):
    """Na virada: até 15 min depois só mostra; depois grava o resultado fechado, que não muda mais; some em 7 dias."""
    global PEDIDOS
    ant_ini = INICIO
    prox_ini, _ = gerar.mes_de(FIM)
    guardados = PEDIDOS
    meio = ant_ini + datetime.timedelta(days=10)
    PEDIDOS = [
        pedido('Campeao', 900, meio, email='c@x.com'),
        pedido('CampeaoVelho', 200, meio, email='c@x.com'),   # mesma pessoa: não pode aparecer duas vezes no pódio
        pedido('Vice', 800, meio, email='v@x.com'),
        pedido('Bronze', 700, meio, email='b@x.com', cpf='55566677788'),
        pedido('Quarto', 100, meio, email='q@x.com'),
        pedido('UltimoMinuto', 1000, FIM - datetime.timedelta(seconds=30)),  # 23:59:30: conta no mês que acabou
        pedido('Madrugada', 5000, FIM + datetime.timedelta(seconds=30)),     # 00:00:30: já é o mês novo
    ]
    saida = os.path.join(pasta, 'virada', 'top.json')
    os.makedirs(os.path.dirname(saida))
    arq = os.path.join(pasta, 'virada', 'resultado-%s.json' % ant_ini.strftime('%Y-%m'))

    out = rodar(env, saida, FIM + datetime.timedelta(minutes=5))
    d = json.load(open(saida, encoding='utf-8'))
    assert not os.path.exists(arq), 'gravou o resultado antes da folga'
    v = d['vencedores']
    assert v['mes'] == ant_ini.strftime('%Y-%m') and [t['nick'] for t in v['top']] == ['Campeao', 'UltimoMinuto', 'Vice'], v
    assert d['mes'] == FIM.strftime('%Y-%m') and [t['nick'] for t in d['top']] == ['Madrugada'], d['top']
    assert datetime.datetime.fromisoformat(v['mostrar_ate']) == FIM + datetime.timedelta(days=7)

    out += rodar(env, saida, FIM + datetime.timedelta(minutes=20))
    r = json.load(open(arq, encoding='utf-8'))
    assert [t['nick'] for t in r['top']] == ['Campeao', 'UltimoMinuto', 'Vice', 'Bronze', 'Quarto'], r['top']
    assert 'fechado_em' in r and 'resultado fechado' in out
    # o resultado fechado não muda mais, nem com compra nova "do mês passado" aparecendo depois
    PEDIDOS = PEDIDOS + [pedido('Atrasado', 99999, FIM - datetime.timedelta(hours=1))]
    antes = open(arq, encoding='utf-8').read()
    out += rodar(env, saida, FIM + datetime.timedelta(hours=3))
    assert open(arq, encoding='utf-8').read() == antes
    d = json.load(open(saida, encoding='utf-8'))
    assert [t['nick'] for t in d['vencedores']['top']] == ['Campeao', 'UltimoMinuto', 'Vice']
    # depois de 7 dias o pódio do mês passado sai do top.json
    rodar(env, saida, FIM + datetime.timedelta(days=7, minutes=1))
    assert 'vencedores' not in json.load(open(saida, encoding='utf-8'))

    # nada de CPF, e-mail ou valor no log nem nos arquivos publicados
    textos = out + open(saida, encoding='utf-8').read() + open(arq, encoding='utf-8').read()
    for proibido in ('@', '55566677788', '900', '99999', 'price', 'email'):
        assert proibido not in textos, proibido
    PEDIDOS = guardados


def main():
    srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Falsa)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    pasta = tempfile.mkdtemp()
    saida = os.path.join(pasta, 'top.json')
    env = dict(os.environ, CENTRALCART_API='http://127.0.0.1:%d' % srv.server_port, CENTRALCART_API_KEY='chave-de-teste', PYTHONIOENCODING='utf-8')
    aqui = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(aqui, 'config.json'), encoding='utf-8') as f:
        assert 'excluir' in json.load(f)
    out = rodar(env, saida, AGORA)
    print(out.strip())
    d = json.load(open(saida, encoding='utf-8'))
    top = d['top']
    print(json.dumps(d, ensure_ascii=False))
    # 1) soma por nick sem diferenciar maiúscula; 2) ordem; 3) dez no máximo
    assert [t['nick'] for t in top[:3]] == ['LIONS', 'Filipinho', 'am4ymon'], top[:3]
    assert len(top) == 10 and [t['pos'] for t in top] == list(range(1, 11))
    # porcentagem = caminho até a posição de cima: 400/500 = 80, 250/400 = 62, líder = 100
    assert [t['pct'] for t in top[:3]] == [100, 80, 62], top[:3]
    assert all(1 <= t['pct'] <= 99 for t in top[1:])
    # quem não entra: mês passado, estornado, sem nick, valor zero
    nicks = {t['nick'] for t in top}
    assert not nicks & {'MesPassado', 'Estornado', 'Zerado', ''}, nicks
    # nenhum valor em dinheiro no arquivo: só as chaves esperadas e nenhum número além de posição e porcentagem
    assert set(d) == {'mes', 'mes_nome', 'resultado_em', 'mudou_em', 'top'} and all(set(t) == {'pos', 'nick', 'pct'} for t in top)
    texto = open(saida, encoding='utf-8').read()
    assert '9999' not in texto and '500' not in texto and 'price' not in texto
    assert d['mes'] == INICIO.strftime('%Y-%m') and d['resultado_em'] == FIM.isoformat()
    # a chave vai no cabeçalho e o filtro pede só aprovados; paginou até o fim
    assert all(a == 'Bearer chave-de-teste' and q['status'] == ['APPROVED'] for a, q in LISTAS) and len(LISTAS) == 3, len(LISTAS)
    # o CPF é buscado no detalhe, um pedido por nick, só dos maiores nicks
    assert DETALHES and all(a == 'Bearer chave-de-teste' for a, _ in DETALHES)
    assert len(DETALHES) <= gerar.NICKS_COM_CPF and len({p for _, p in DETALHES}) == len(DETALHES), DETALHES
    # rodar de novo sem mudança não regrava (o agendamento só publica quando o ranking muda)
    antes = os.path.getmtime(saida)
    out = rodar(env, saida, AGORA + datetime.timedelta(minutes=5))
    assert 'sem mudança' in out and os.path.getmtime(saida) == antes, out
    # lista de exclusão (config.json): a conta de teste da equipe sai do ranking
    com_staff = PEDIDOS + [pedido('StaffTeste', 9999, MEIO)]
    rank = gerar.ranking(com_staff, INICIO, FIM, excluir=['stafftESTE'])
    assert 'StaffTeste' not in [n for n, _ in rank] and rank[0][0] == 'LIONS'
    assert gerar.ranking(com_staff, INICIO, FIM)[0][0] == 'StaffTeste'
    # sem chave: avisa e sai sem erro
    env2 = dict(env)
    env2.pop('CENTRALCART_API_KEY')
    r = subprocess.run([sys.executable, os.path.join(aqui, 'gerar.py'), os.path.join(pasta, 'x.json')], env=env2, capture_output=True, text=True, encoding='utf-8')
    assert r.returncode == 0 and 'sem CENTRALCART_API_KEY' in r.stdout and not os.path.exists(os.path.join(pasta, 'x.json'))
    teste_mesma_pessoa()
    teste_virada(env, pasta)
    print('OK')


if __name__ == '__main__':
    main()
