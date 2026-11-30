# NOTES — Tópico: Junções (JOIN por laço aninhado e por hash)
 
**Integrantes:** _(preencher)_
**Arquivos do tópico:** `m5.py` (implementação), `test_m5.py` (testes)
**Como rodar:** `python m5.py` (demonstração) · `python test_m5.py` (testes) · `python m5.py banco.db [hash|laco]` (SQL pelo stdin)
 
---
 
## 1. O que o tópico adiciona
 
Consultas do tipo:
 
```sql
SELECT * FROM aluno JOIN matricula ON aluno.id = matricula.aluno_id;
SELECT aluno.nome, matricula.disciplina FROM aluno JOIN matricula ON aluno.id = matricula.aluno_id;
```
 
O JOIN é uma junção por igualdade (equi-join) entre duas tabelas. Há dois algoritmos, escolhidos por parâmetro (`estrategia="laco"` ou `"hash"`, padrão `hash`).
 
## 2. O que precisou mudar no minidb
 
| Módulo | Mudança |
|---|---|
| `m4.py` (tokenizador) | `PALAVRAS` ganhou `"JOIN"` e `"ON"`; o conjunto de símbolos ganhou `"."` (para `tabela.coluna`). **Só 2 linhas.** |
| `m5.py` (novo) | `ParserJoin` (herda de `Parser` do M4), análise semântica do JOIN, os dois algoritmos e `executa_m5`. |
| `m1_2.py`, `m2.py`, `m3.py` | Sem mudanças. |
 
Reaproveitado de módulos anteriores:
 
- **M2 (Cache):** toda leitura de página passa por `cache.fixa()` / `cache.solta()`, via `le_registros` do M4. Nenhum acesso direto ao Pager.
- **M4 (Catálogo/Esquema):** `catalogo.busca()` devolve a primeira página e o esquema de cada tabela. A validação de colunas e tipos usa o mesmo estilo de `ErroSemantico`.
- **M4 (executa):** comandos sem `JOIN` são delegados ao `executa` original. O `SELECT` simples continua igual.
## 3. Formato em disco (nada novo)
 
O JOIN **não grava nada em disco**. O resultado é produzido em memória, registro a registro, e devolvido como texto.
 
Página de dados de 4096 bytes (formato do M4):
 
```
offset 0..15   cabeçalho "<HHI8s": n_slots (2B) | tam_registro (2B) | num_pagina (4B) | lsn (8B)
offset 16...   registros de tamanho fixo, um após o outro (slot i em 16 + i * tam_registro)
```
 
Registro: `"<"` + `i` para cada INT (4 bytes) + `Ns` para cada CHAR(N).
 
Exemplo usado na demonstração:
 
| Tabela | Colunas | Tamanho do registro | Registros por página |
|---|---|---|---|
| `aluno` | `id INT, nome CHAR(20)` | 24 bytes | 170 |
| `matricula` | `id INT, aluno_id INT, disciplina CHAR(12)` | 20 bytes | 204 |
 
Cada tabela do M4 ocupa **uma página de dados**, e isso limita o tamanho das tabelas na demonstração.
 
Registro de saída do JOIN: tupla `registro_esquerda + registro_direita`. A projeção (`SELECT a, b`) escolhe índices dessa tupla concatenada.
 
## 4. Algoritmos
 
### 4.1 Laço aninhado (`junta_laco_aninhado`)
 
```
para cada registro E da tabela esquerda:
    para cada registro D da tabela direita:
        se E.chave == D.chave: emite E + D
```
 
- Custo: **|E| × |D|** comparações.
- A tabela direita é relida inteira a cada registro da esquerda (um novo `le_registros` por registro externo). Isso dá 1 + |E| chamadas a `fixa()`.
- Mantém 2 páginas fixadas ao mesmo tempo (externa e interna).
- Vantagem: simples, não usa memória extra e serviria para condições que não sejam igualdade.
### 4.2 Hash (`junta_hash`)
 
1. **Construção:** varre a **menor** tabela uma vez e monta `chave -> [registros]` (um `dict` do Python).
2. **Prova:** varre a outra tabela uma vez; para cada registro, consulta a hash e emite os pares.
- Custo: **|E| + |D|** operações (cada tabela é lida uma vez).
- A tabela menor é escolhida com `conta_registros`, que lê só o `n_slots` do cabeçalho da página.
- A saída sai sempre como esquerda + direita, qualquer que seja o lado construído.
- Limitações: só serve para igualdade; a hash precisa caber em memória.
### 4.3 Medição (100 alunos × 150 matrículas)
 
| | comparações | inserções na hash | sondagens | `fixa()` |
|---|---|---|---|---|
| laço aninhado | 15.000 | 0 | 0 | 101 |
| hash | 0 | 100 | 150 | 4 |
 
Nos 4 `fixa()` do hash: 2 vêm de `conta_registros` e 2 das varreduras. Os dois algoritmos devolvem as mesmas 150 linhas.
 
## 5. Decisões de projeto
 
1. **Lista por chave na hash.** A chave pode se repetir (1:N e N:N); com lista, todos os pares saem.
2. **`.get()` na prova, não `[]`.** Com `defaultdict`, `[]` criaria entradas para chaves ausentes.
3. **Construir na menor tabela.** Gasta menos memória na hash.
4. **Ordem de saída diferente entre os algoritmos.** O laço sai na ordem da tabela esquerda; o hash, na ordem da tabela provada. SQL não garante ordem, então os testes comparam resultados ordenados.
5. **Parser separado (`ParserJoin`).** Evita alterar o `select()` do M4 e arriscar quebrar o que já funcionava.
6. **Coluna ambígua é erro.** Se `id` existe nas duas tabelas e vem sem prefixo, o erro sugere `tabela.coluna`.
7. **Tipos precisam bater no ON** (INT com INT, CHAR com CHAR); senão, `ErroSemantico`.
