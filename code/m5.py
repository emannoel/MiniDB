import os
import struct
import sys
from collections import defaultdict

from m1_2 import Pager
from m2 import Cache
from m4 import (
    Catalogo, ErroLexico, ErroSemantico, ErroSintatico, Parser,
    executa as executa_m4, le_registros, tokeniza,
)


# Estatísticas: servem para COMPARAR os dois algoritmos na demonstração

class Estatisticas:
    def __init__(self):
        self.comparacoes = 0      # laço aninhado: pares (esq, dir) testados
        self.insercoes_hash = 0   # hash: registros inseridos na tabela hash (fase de construção)
        self.sondagens = 0        # hash: consultas à tabela hash (fase de prova)
        self.paginas_fixadas = 0  # quantas vezes o Cache.fixa() foi chamado (acertos + faltas)
        self.lado_construcao = None

    def __repr__(self):
        return (f"comparacoes={self.comparacoes} insercoes_hash={self.insercoes_hash} "
                f"sondagens={self.sondagens} paginas_fixadas={self.paginas_fixadas}")


# Algoritmo 1 — JOIN por laço aninhado (nested loop join)

def junta_laco_aninhado(cache: Cache, esq, dir_, i_esq: int, i_dir: int, est: Estatisticas):
    """
    Para CADA registro da tabela externa (esquerda), varre a tabela interna (direita)
    inteira e compara as chaves. Custo: |E| x |D| comparações.
    Cada nova varredura da interna é um novo le_registros(): 1 fixa() por registro externo.
    """
    prim_e, esquema_e = esq
    prim_d, esquema_d = dir_
    for reg_e in le_registros(cache, prim_e, esquema_e):
        for reg_d in le_registros(cache, prim_d, esquema_d):
            est.comparacoes += 1
            if reg_e[i_esq] == reg_d[i_dir]:
                yield reg_e + reg_d


# Algoritmo 2 — JOIN por hash (hash join)

def conta_registros(cache: Cache, pagina: int) -> int:
    """Lê só o cabeçalho da página de dados (n_slots) para saber o tamanho da tabela."""
    buf = cache.fixa(pagina)
    try:
        n_slots, _, _, _ = struct.unpack_from("<HHI8s", buf, 0)
        return n_slots
    finally:
        cache.solta(pagina)


def junta_hash(cache: Cache, esq, dir_, i_esq: int, i_dir: int, est: Estatisticas):
    """
    Fase 1 (construção): varre a MENOR tabela uma vez e monta  chave -> [registros]  em memória.
    Fase 2 (prova):      varre a outra tabela uma vez e, para cada registro, consulta a hash.
    Custo: |E| + |D| operações (cada tabela é lida uma única vez).
    A saída sempre sai como (registro_esq + registro_dir), seja qual for o lado construído.
    """
    prim_e, esquema_e = esq
    prim_d, esquema_d = dir_
    constroi_esq = conta_registros(cache, prim_e) <= conta_registros(cache, prim_d)
    est.lado_construcao = "esquerda" if constroi_esq else "direita"

    if constroi_esq:
        (p_cons, s_cons, i_cons) = (prim_e, esquema_e, i_esq)
        (p_prova, s_prova, i_prova) = (prim_d, esquema_d, i_dir)
    else:
        (p_cons, s_cons, i_cons) = (prim_d, esquema_d, i_dir)
        (p_prova, s_prova, i_prova) = (prim_e, esquema_e, i_esq)

    # Construção. Lista por chave: a chave pode se repetir (relação 1:N / N:N).
    tabela_hash = defaultdict(list)
    for reg in le_registros(cache, p_cons, s_cons):
        est.insercoes_hash += 1
        tabela_hash[reg[i_cons]].append(reg)

    # Prova. .get() e não [], senão o defaultdict INSERIRIA a chave ausente.
    for reg in le_registros(cache, p_prova, s_prova):
        est.sondagens += 1
        for par in tabela_hash.get(reg[i_prova], ()):
            yield (par + reg) if constroi_esq else (reg + par)


ESTRATEGIAS = {"laco": junta_laco_aninhado, "hash": junta_hash}


# Parser do JOIN (herda do Parser do M4)

class ParserJoin(Parser):
    def ref_coluna(self) -> tuple[str | None, str]:
        """coluna  ou  tabela.coluna  ->  (tabela|None, coluna)"""
        nome = self.espera("NOME")
        if self.aceita("SIMBOLO", "."):
            return (nome, self.espera("NOME"))
        return (None, nome)

    def select_join(self) -> dict:
        self.espera("PALAVRA", "SELECT")
        if self.aceita("SIMBOLO", "*"):
            colunas = ["*"]
        else:
            colunas = [self.ref_coluna()]
            while self.aceita("SIMBOLO", ","):
                colunas.append(self.ref_coluna())
        self.espera("PALAVRA", "FROM")
        esq = self.espera("NOME")
        self.espera("PALAVRA", "JOIN")
        dir_ = self.espera("NOME")
        self.espera("PALAVRA", "ON")
        c1 = self.ref_coluna()
        self.espera("SIMBOLO", "=")
        c2 = self.ref_coluna()
        self.aceita("SIMBOLO", ";")
        self.espera("FIM")
        return {"op": "JOIN", "colunas": colunas, "esq": esq, "dir": dir_, "on": (c1, c2)}


# Análise semântica + execução

def _resolve(ref, nomes: dict[str, list[str]]) -> tuple[str, int]:
    """(tabela|None, coluna) -> (tabela, índice da coluna nela). Detecta coluna ambígua."""
    tab, col = ref
    if tab is not None:
        if tab not in nomes:
            raise ErroSemantico(f"tabela {tab} não participa do JOIN")
        if col not in nomes[tab]:
            raise ErroSemantico(f"coluna {col} não existe em {tab}")
        return tab, nomes[tab].index(col)
    donas = [t for t, cols in nomes.items() if col in cols]
    if not donas:
        raise ErroSemantico(f"coluna {col} não existe em nenhuma tabela do JOIN")
    if len(donas) > 1:
        raise ErroSemantico(f"coluna {col} é ambígua: use {donas[0]}.{col} ou {donas[1]}.{col}")
    return donas[0], nomes[donas[0]].index(col)


def executa_join(arvore: dict, catalogo: Catalogo, cache: Cache,
                 estrategia: str, est: Estatisticas) -> str:
    if estrategia not in ESTRATEGIAS:
        raise ErroSemantico(f"estratégia {estrategia!r} desconhecida (use 'laco' ou 'hash')")
    esq, dir_ = arvore["esq"], arvore["dir"]
    if esq == dir_:
        raise ErroSemantico("auto-junção não suportada (o minidb não tem apelidos de tabela)")

    prim_e, esquema_e = catalogo.busca(esq)
    prim_d, esquema_d = catalogo.busca(dir_)
    nomes = {esq: [c[0] for c in esquema_e.colunas], dir_: [c[0] for c in esquema_d.colunas]}

    # Condição ON: uma coluna de cada tabela, na ordem que o usuário escreveu
    (t1, i1), (t2, i2) = (_resolve(r, nomes) for r in arvore["on"])
    if t1 == t2:
        raise ErroSemantico("o ON deve comparar uma coluna de cada tabela")
    i_esq, i_dir = (i1, i2) if t1 == esq else (i2, i1)
    tipo_e, tipo_d = esquema_e.colunas[i_esq][1], esquema_d.colunas[i_dir][1]
    if tipo_e != tipo_d:
        raise ErroSemantico(f"ON compara tipos diferentes: {tipo_e} com {tipo_d}")

    # Projeção sobre o registro concatenado (colunas da esquerda, depois as da direita)
    if arvore["colunas"] == ["*"]:
        indices = list(range(len(nomes[esq]) + len(nomes[dir_])))
    else:
        indices = []
        for ref in arvore["colunas"]:
            t, i = _resolve(ref, nomes)
            indices.append(i if t == esq else len(nomes[esq]) + i)

    antes = cache.acertos + cache.faltas
    linhas = []
    for reg in ESTRATEGIAS[estrategia](cache, (prim_e, esquema_e), (prim_d, esquema_d),
                                       i_esq, i_dir, est):
        linhas.append("|".join(str(reg[i]) for i in indices))
    est.paginas_fixadas = (cache.acertos + cache.faltas) - antes

    linhas.append(f"({len(linhas)} linhas)")
    return "\n".join(linhas)


def executa_m5(sql: str, catalogo: Catalogo, cache: Cache,
               estrategia: str = "hash", est: Estatisticas | None = None) -> str:
    """Igual ao executa() do M4, mas entende SELECT ... JOIN ... ON. O resto é delegado ao M4."""
    tokens = tokeniza(sql)
    if ("PALAVRA", "JOIN") not in tokens:
        return executa_m4(sql, catalogo, cache)
    arvore = ParserJoin(tokens).select_join()
    return executa_join(arvore, catalogo, cache, estrategia, est or Estatisticas())


# Demonstração (python m5.py)  |  modo interativo (python m5.py banco.db [hash|laco])

def _demo():
    arq = "teste_m5.db"
    if os.path.exists(arq):
        os.remove(arq)
    pager = Pager(arq)
    cache = Cache(pager, capacidade=16)
    cat = Catalogo(cache)

    def sql(cmd, **kw):
        return executa_m5(cmd, cat, cache, **kw)

    sql("CREATE TABLE aluno (id INT, nome CHAR(20));")
    sql("CREATE TABLE matricula (id INT, aluno_id INT, disciplina CHAR(12));")
    for i in range(1, 101):                                  # 100 alunos
        sql(f"INSERT INTO aluno VALUES ({i}, 'Aluno{i}');")
    for i in range(1, 151):                                  # 150 matrículas (aluno 1..100, alguns repetidos)
        sql(f"INSERT INTO matricula VALUES ({i}, {(i * 7) % 100 + 1}, 'BD{i % 3 + 1}');")

    consulta = ("SELECT aluno.nome, matricula.disciplina FROM aluno "
                "JOIN matricula ON aluno.id = matricula.aluno_id;")
    print(f"SQL> {consulta}\n")

    resultados = {}
    for estrategia in ("laco", "hash"):
        est = Estatisticas()
        saida = sql(consulta, estrategia=estrategia, est=est)
        resultados[estrategia] = sorted(saida.splitlines()[:-1])
        print(f"[{estrategia:>4}] {saida.splitlines()[-1]}  ->  {est}"
              + (f"  (construiu a hash na tabela da {est.lado_construcao})" if estrategia == "hash" else ""))

    iguais = resultados["laco"] == resultados["hash"]
    print(f"\nMesmo conjunto de linhas nas duas estratégias? {iguais}")
    print("\nPrimeiras linhas (hash):")
    print("\n".join(sql(consulta, estrategia="hash").splitlines()[:5]))

    cache.descarrega()
    pager.fecha()


if __name__ == "__main__":
    if len(sys.argv) > 1:
        estrategia = sys.argv[2] if len(sys.argv) > 2 else "hash"
        pager = Pager(sys.argv[1])
        cache = Cache(pager)
        catalogo = Catalogo(cache)
        try:
            for linha in sys.stdin:
                if linha.strip():
                    try:
                        print(executa_m5(linha, catalogo, cache, estrategia))
                    except (ErroLexico, ErroSintatico, ErroSemantico, RuntimeError) as e:
                        print(f"{type(e).__name__}: {e}")
        finally:
            cache.descarrega()
            pager.fecha()
    else:
        _demo()
