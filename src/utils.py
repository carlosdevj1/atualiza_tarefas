"""
Utilitários: logging, checkpoint, formatação de valores.
"""

import os
import json
import logging
import re
import sys
import tempfile
from datetime import datetime
from pathlib import Path

try:
    import msvcrt
except ImportError:
    msvcrt = None

import config


# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

def configurar_log() -> logging.Logger:
    """Configura e retorna o logger principal da automação.

    Log unificado diário em LOG_CENTRAL_PASTA (automacao_YYYYMMDD.log),
    compartilhado pelas 3 automações. LOG_PASTA continua servindo os checkpoints.
    """
    Path(config.LOG_PASTA).mkdir(parents=True, exist_ok=True)
    Path(config.LOG_CENTRAL_PASTA).mkdir(parents=True, exist_ok=True)
    nome_arquivo = datetime.now().strftime("automacao_%Y%m%d.log")
    caminho_log = os.path.join(config.LOG_CENTRAL_PASTA, nome_arquivo)

    logger = logging.getLogger("atualiza_tarefas")
    logger.setLevel(logging.DEBUG)

    # Handler arquivo central (diário, unificado para as 3 automações)
    fh = logging.FileHandler(caminho_log, encoding="utf-8")
    fh.setLevel(logging.DEBUG)

    # Handler console
    ch = logging.StreamHandler(sys.stdout)
    ch.setLevel(logging.INFO)

    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] [%(name)s] %(message)s",
        datefmt="%d/%m/%Y %H:%M:%S",
    )
    fh.setFormatter(fmt)
    ch.setFormatter(fmt)

    logger.addHandler(fh)
    logger.addHandler(ch)
    return logger


# ---------------------------------------------------------------------------
# Checkpoint
# ---------------------------------------------------------------------------

CHECKPOINT_FILE = os.path.join(config.LOG_PASTA, "checkpoint.json")


def carregar_checkpoint() -> dict:
    """Retorna dict com processos já concluídos: {proc_id: info}."""
    if os.path.exists(CHECKPOINT_FILE):
        with open(CHECKPOINT_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def _salvar_checkpoint_atomico(checkpoint: dict) -> None:
    """Persiste o checkpoint de forma atomica (temp + os.replace).

    Usa lock de arquivo (msvcrt) para serializar a escrita entre instancias
    concorrentes da mesma automacao, evitando perda de registros.
    """
    Path(config.LOG_PASTA).mkdir(parents=True, exist_ok=True)

    lock_path = CHECKPOINT_FILE + ".lock"
    lock_fh = open(lock_path, "a+")
    try:
        if msvcrt is not None:
            msvcrt.locking(lock_fh.fileno(), msvcrt.LK_LOCK, 1)
        # Re-carrega do disco para nao sobrescrever registros de outras instancias
        dados = {}
        if os.path.exists(CHECKPOINT_FILE):
            try:
                with open(CHECKPOINT_FILE, "r", encoding="utf-8") as f:
                    dados = json.load(f)
            except Exception:
                dados = {}
        dados.update(checkpoint)

        fd, tmp = tempfile.mkstemp(dir=str(Path(config.LOG_PASTA)), suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(dados, f, ensure_ascii=False, indent=2)
            os.replace(tmp, CHECKPOINT_FILE)
        except Exception:
            try:
                os.unlink(tmp)
            except Exception:
                pass
            raise
    finally:
        try:
            if msvcrt is not None:
                lock_fh.seek(0)
                msvcrt.locking(lock_fh.fileno(), msvcrt.LK_UNLCK, 1)
        except Exception:
            pass
        lock_fh.close()


def salvar_checkpoint(checkpoint: dict) -> None:
    """Persiste o checkpoint em disco."""
    _salvar_checkpoint_atomico(checkpoint)


def marcar_concluido(checkpoint: dict, proc_id: str, info: dict) -> None:
    """Marca um processo como concluído no checkpoint e salva."""
    checkpoint[str(proc_id)] = {
        "concluido_em": datetime.now().isoformat(),
        **info
    }
    salvar_checkpoint(checkpoint)


# ---------------------------------------------------------------------------
# Formatação de valores monetários
# ---------------------------------------------------------------------------

def valor_para_float(texto: str) -> float:
    """
    Converte texto monetário brasileiro para float.
    Exemplos: "R$ 470,00" → 470.0 | "1.234,56" → 1234.56 | "470" → 470.0
    """
    if not texto:
        return 0.0
    # Remove símbolo R$, espaços e pontos de milhar
    limpo = re.sub(r"[R$\s.]", "", texto).replace(",", ".")
    try:
        return float(limpo)
    except ValueError:
        return 0.0


def float_para_br(valor: float) -> str:
    """
    Converte float para formato monetário brasileiro sem R$.
    Exemplo: 470.0 → "470,00"
    """
    return f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def data_hoje() -> str:
    """Retorna a data de hoje no formato DD/MM/YYYY."""
    return datetime.now().strftime("%d/%m/%Y")


# ---------------------------------------------------------------------------
# Exportacao Excel
# ---------------------------------------------------------------------------

def exportar_relatorio_diario(resultados: list, pasta: str = None) -> str:
    """
    Gera Excel com relatorio das tarefas atualizadas.
    Colunas: Data, Proc_ID, Placa, Cliente, CPF, Tarefa, Status_Ant, Status_Novo, Data_Hora
    """
    try:
        import openpyxl
    except ImportError:
        return ""

    if pasta is None:
        pasta = str(Path(__file__).parent.parent / "relatorios")

    Path(pasta).mkdir(parents=True, exist_ok=True)
    nome = "atualiza_tarefas_{}.xlsx".format(datetime.now().strftime("%Y%m%d"))
    caminho = os.path.join(pasta, nome)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Tarefas Atualizadas"
    ws.append(["Autodespa", "Placa", "Cliente", "CPF", "KaizenDesk"])

    for r in resultados:
        for t in r.get("tarefas_atualizadas", []):
            if t.get("nome") != "Primeiro emplacamento":
                continue
            ws.append([
                r.get("proc_id", ""),
                r.get("placa", ""),
                r.get("cliente", ""),
                r.get("cpf", ""),
                r.get("cliente_id", ""),
            ])

    wb.save(caminho)
    return caminho
