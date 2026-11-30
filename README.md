# Top doadores do mês (Pokémania)

Calcula o top 10 doadores do mês da loja da Pokémania e publica um arquivo pequeno, que a página
[Top doadores](https://www.pokemania.com.br/post/top-doadores) da loja lê para montar o ranking.

O arquivo publicado tem **só nicks e porcentagens**. Nenhum valor em dinheiro sai daqui.

- Publicado em: <https://pokemaniabrasil.github.io/top-doadores/top.json>
- Atualiza sozinho a cada 5 minutos, mais ou menos (GitHub Actions). O GitHub Pages guarda o arquivo em cache por uns
  10 minutos, então uma compra pode levar até uns 15 a 20 minutos para aparecer.

## Como funciona

1. `gerar.py` lê na API da CentralCart os pedidos **aprovados** do mês (fuso de Brasília), soma por nick e ordena.
2. Para cada posição grava a porcentagem do caminho até a posição de cima. Exemplo: o 2º com 80 já tem 80% do que o
   1º doou. O líder fica com 100.
3. O workflow (`.github/workflows/atualizar.yml`) roda o script e, se o ranking mudou, grava o `top.json` na
   branch `gh-pages`.
4. **É uma corrente:** cada rodada espera 5 minutos (temporizador do ambiente `espera`, que não ocupa máquina), roda e
   chama a próxima. O agendamento do GitHub fica só de vigia, para recomeçar a corrente se ela parar: sozinho ele
   atrasa demais (em 2026-11-13 não disparou nenhuma vez em uma hora).

Para parar a corrente: crie a variável `TOP_PARAR=1` em Settings > Secrets and variables > Actions > Variables, ou
desative o workflow. Para recomeçar, apague a variável e rode o workflow uma vez à mão (Actions > Run workflow).

Vale a data do pagamento. Pedido estornado, contestado ou cancelado deixa de contar na próxima rodada.

## Mesma pessoa com dois nicks

Quem troca o nick da conta original (ou compra com outro nome) aparece **uma vez só**: os nicks que usaram o mesmo
**e-mail** ou o mesmo **CPF** somam juntos e aparecem com o nick que **mais gastou**. Assim ninguém ocupa duas posições
no pódio.

- O e-mail vem na lista de pedidos. O CPF só vem no detalhe de cada pedido, então o script consulta um pedido de cada
  um dos 40 maiores nicks por rodada (a API aceita 120 leituras por minuto).
- CPF e e-mail ficam **só na memória** durante a rodada: não vão para arquivo, para o `top.json` nem para o log (o
  repositório é público). No log aparece só a contagem (`CPF: 40 pedidos consultados, 38 com CPF, 0 falhas`).
- Irmãos que pagam com o CPF dos pais viram um só. Para separar, use `separar` no `config.json`. Para juntar dois nicks
  à mão, use `juntar` (`"NickQueAparece": ["OutroNick"]`).

## Virada do mês

- A contagem fecha à meia-noite, no fuso de Brasília (vale a data do pagamento: 23:59 conta, 00:00 já é o mês novo).
- Na primeira rodada 15 minutos depois da virada, o script grava o resultado fechado em `resultado-AAAA-MM.json`
  (top 10, ao lado do `top.json`). Ele **não muda mais**: é por ele que se confere quem ganhou.
- Por 7 dias (`vencedores_dias` no `config.json`) o `top.json` leva o campo `vencedores` com o pódio do mês que acabou,
  e a página mostra "Vencedores de <mês>" em cima do ranking novo.

```json
{
  "mes": "2026-11",
  "mes_nome": "novembro",
  "resultado_em": "2026-12-01T00:00:00-03:00",
  "mudou_em": "2026-11-13T16:52:33-03:00",
  "top": [
    {"pos": 1, "nick": "Jogador", "pct": 100},
    {"pos": 2, "nick": "Outro", "pct": 80}
  ]
}
```

## A chave da CentralCart

O agendamento precisa de uma chave de API da loja **só com a permissão de leitura de pedidos**:

1. No painel da CentralCart: Configurações > Integrações > gerar chave, marcando só a leitura de pedidos.
2. Neste repositório: Settings > Secrets and variables > Actions > New repository secret, com o nome
   `CENTRALCART_API_KEY`.

A chave nunca entra no código. Sem ela o script avisa e não publica nada.

## config.json

```json
{
  "excluir": ["NickDeTeste"],
  "juntar": {"NickQueAparece": ["OutroNick"]},
  "separar": [["Irmao1", "Irmao2"]],
  "vencedores_dias": 7
}
```

- `excluir`: contas de teste ou da equipe saem do ranking.
- `juntar` / `separar`: correções à mão da junção por e-mail e CPF.
- `vencedores_dias`: por quantos dias o pódio do mês que acabou aparece.

## Testar

```bash
python teste.py
```

O teste sobe uma CentralCart de mentira na própria máquina: não usa chave nem internet.
