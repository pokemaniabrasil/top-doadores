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

## Cada nick conta sozinho

O ranking é o mesmo da CentralCart (lista de clientes e widget "Doadores do mês"): soma os pedidos de cada nick e mais
nada. De 2026-11-30 a 2026-12-19 os nicks com o mesmo e-mail ou CPF somavam juntos, mas um jogador comprando para outro
fazia os dois virarem um só e passarem quem tinha doado mais.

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
  "vencedores_dias": 7
}
```

- `excluir`: contas de teste ou da equipe saem do ranking.
- `vencedores_dias`: por quantos dias o pódio do mês que acabou aparece.

## Testar

```bash
python teste.py
```

O teste sobe uma CentralCart de mentira na própria máquina: não usa chave nem internet.
