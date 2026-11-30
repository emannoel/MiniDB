"""
Testes essenciais do JOIN (M5).  Rodar:  python test_m5.py

Cenário usado quase sempre:

    aluno:  (1, Ana)  (2, Bruno)  (3, Carla)
    curso:  (10, aluno 1, BD)  (11, aluno 1, SO)  (12, aluno 2, Redes)

Resultado esperado do JOIN (Carla não tem curso, então não aparece):
    Ana-BD, Ana-SO, Bruno-Redes
"""
import os

from m1_2 import Pager
from m2 import Cache
from m4 import Catalogo, ErroSemantico
from m5 import Estatisticas, executa_m5

ARQUIVO = "teste_m5.db"
JOIN = "SELECT * FROM aluno JOIN curso ON aluno.id = curso.aluno_id;"


# ---------- funções de apoio ----------

def novo_banco():
    """Cria um banco vazio com as tabelas aluno e curso."""
    if os.path.exists(ARQUIVO):
        os.remove(ARQUIVO)
    pager = Pager(ARQUIVO)
    cache = Cache(pager)
    cat = Catalogo(cache)
    sql(cat, cache, "CREATE TABLE aluno (id INT, nome CHAR(20));")
    sql(cat, cache, "CREATE TABLE curso (cod INT, aluno_id INT, titulo CHAR(10));")
    return pager, cache, cat


def sql(cat, cache, comando, estrategia="hash", est=None):
    return executa_m5(comando, cat, cache, estrategia, est)


def linhas(cat, cache, comando, estrategia):
    """Linhas do resultado em ordem alfabética (a ordem do SQL não é garantida)."""
    return sorted(sql(cat, cache, comando, estrategia).splitlines()[:-1])


def dados_basicos(cat, cache):
    for id_, nome in [(1, "Ana"), (2, "Bruno"), (3, "Carla")]:
        sql(cat, cache, f"INSERT INTO aluno VALUES ({id_}, '{nome}');")
    for cod, aluno, titulo in [(10, 1, "BD"), (11, 1, "SO"), (12, 2, "Redes")]:
        sql(cat, cache, f"INSERT INTO curso VALUES ({cod}, {aluno}, '{titulo}');")


# ---------- o resultado está certo? ----------

def teste_resultado_correto_nos_dois_algoritmos(cat, cache):
    dados_basicos(cat, cache)
    esperado = ["1|Ana|10|1|BD", "1|Ana|11|1|SO", "2|Bruno|12|2|Redes"]
    assert linhas(cat, cache, JOIN, "laco") == esperado
    assert linhas(cat, cache, JOIN, "hash") == esperado


def teste_sem_correspondencia_devolve_zero_linhas(cat, cache):
    sql(cat, cache, "INSERT INTO aluno VALUES (1, 'Ana');")
    sql(cat, cache, "INSERT INTO curso VALUES (10, 99, 'BD');")   # aluno 99 não existe
    assert sql(cat, cache, JOIN, "laco") == "(0 linhas)"
    assert sql(cat, cache, JOIN, "hash") == "(0 linhas)"


def teste_chave_repetida_gera_todos_os_pares(cat, cache):
    # 3 alunos com id 7 e 2 cursos do aluno 7  ->  3 x 2 = 6 pares
    for nome in ("A", "B", "C"):
        sql(cat, cache, f"INSERT INTO aluno VALUES (7, '{nome}');")
    for cod in (1, 2):
        sql(cat, cache, f"INSERT INTO curso VALUES ({cod}, 7, 'X');")
    assert len(linhas(cat, cache, JOIN, "laco")) == 6
    assert len(linhas(cat, cache, JOIN, "hash")) == 6


def teste_hash_certo_mesmo_quando_constroi_do_lado_direito(cat, cache):
    # esquerda (aluno) maior que a direita (curso): a hash é montada em curso
    for i in range(1, 6):
        sql(cat, cache, f"INSERT INTO aluno VALUES ({i}, 'N{i}');")
    sql(cat, cache, "INSERT INTO curso VALUES (10, 2, 'BD');")
    est = Estatisticas()
    resultado = sql(cat, cache, JOIN, "hash", est)
    assert est.lado_construcao == "direita"
    assert resultado == "2|N2|10|2|BD\n(1 linhas)"      # colunas na ordem certa


# ---------- o custo é o esperado? ----------

def teste_custo_dos_algoritmos(cat, cache):
    dados_basicos(cat, cache)                           # 3 alunos, 3 cursos
    laco, hash_ = Estatisticas(), Estatisticas()
    sql(cat, cache, JOIN, "laco", laco)
    sql(cat, cache, JOIN, "hash", hash_)
    assert laco.comparacoes == 3 * 3                    # todos com todos
    assert hash_.insercoes_hash + hash_.sondagens == 3 + 3   # cada tabela 1 vez


# ---------- colunas e erros ----------

def teste_escolher_colunas(cat, cache):
    dados_basicos(cat, cache)
    consulta = ("SELECT aluno.nome, curso.titulo FROM aluno "
                "JOIN curso ON aluno.id = curso.aluno_id;")
    assert linhas(cat, cache, consulta, "hash") == ["Ana|BD", "Ana|SO", "Bruno|Redes"]


def teste_coluna_ambigua_da_erro(cat, cache):
    sql(cat, cache, "CREATE TABLE p (id INT);")
    sql(cat, cache, "CREATE TABLE q (id INT, p_id INT);")
    try:
        sql(cat, cache, "SELECT * FROM p JOIN q ON id = p_id;")   # 'id' existe nas duas
    except ErroSemantico:
        return
    raise AssertionError("deveria ter dado ErroSemantico")


def teste_tipos_diferentes_no_on_da_erro(cat, cache):
    try:
        sql(cat, cache, "SELECT * FROM aluno JOIN curso ON aluno.nome = curso.aluno_id;")
    except ErroSemantico:
        return
    raise AssertionError("deveria ter dado ErroSemantico")


# ---------- não quebrou o que já existia ----------

def teste_select_simples_continua_funcionando(cat, cache):
    dados_basicos(cat, cache)
    assert sql(cat, cache, "SELECT nome FROM aluno WHERE id = 2;") == "Bruno\n(1 linhas)"


# ---------- execução ----------

TESTES = [
    teste_resultado_correto_nos_dois_algoritmos,
    teste_sem_correspondencia_devolve_zero_linhas,
    teste_chave_repetida_gera_todos_os_pares,
    teste_hash_certo_mesmo_quando_constroi_do_lado_direito,
    teste_custo_dos_algoritmos,
    teste_escolher_colunas,
    teste_coluna_ambigua_da_erro,
    teste_tipos_diferentes_no_on_da_erro,
    teste_select_simples_continua_funcionando,
]

if __name__ == "__main__":
    passaram = 0
    for teste in TESTES:
        pager, cache, cat = novo_banco()        # banco novo para cada teste
        try:
            teste(cat, cache)
            print(f"OK      {teste.__name__}")
            passaram += 1
        except AssertionError as e:
            print(f"FALHOU  {teste.__name__}  {e}")
        finally:
            pager.fecha()
    if os.path.exists(ARQUIVO):
        os.remove(ARQUIVO)
    print(f"\n{passaram}/{len(TESTES)} testes passaram")
