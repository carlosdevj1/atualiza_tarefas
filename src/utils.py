"""
Utilitários: logging, checkpoint, formatação de valores.
"""

import os
import json
import logging
import re
from datetime import datetime
from pathlib import Path

import config


# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

def configurar_log() -> logging.Logger:
    """Configura e retorna o logger principal da automação."""
    Path(config.LOG_PASTA).mkdir(parents=True, exist_ok=True)
    nome_arquivo = datetime.now().strftime("%Y%m%d_%H%M%S") + "_atualiza_tarefas.log"
    caminho_log = os.path.join(config.LOG_PASTA, nome_arquivo)

    logger = logging.getLogger("atualiza_tarefas")
    logger.setLevel(logging.DEBUG)

    # Handler arquivo
    fh = logging.FileHandler(caminho_log, encoding="utf-8")
    fh.setLevel(logging.DEBUG)

    # Handler console
    ch = logging.StreamHandler()
    ch.setLevel(logging.INFO)

    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", datefmt="%H:%M:%S")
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


def salvar_checkpoint(checkpoint: dict) -> None:
    """Persiste o checkpoint em disco."""
    Path(config.LOG_PASTA).mkdir(parents=True, exist_ok=True)
    with open(CHECKPOINT_FILE, "w", encoding="utf-8") as f:
        json.dump(checkpoint, f, ensure_ascii=False, indent=2)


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
    ws.append(["Data", "Proc_ID", "Placa", "Cliente", "CPF", "Cliente_ID_CRM", "Tarefa", "Status_Ant", "Status_Novo", "Data_Recibo", "Validade_CRLV", "Data_Hora"])

    for r in resultados:
        data = datetime.now().strftime("%d/%m/%Y")
        for t in r.get("tarefas_atualizadas", []):
            ws.append([
                data,
                r.get("proc_id", ""),
                r.get("placa", ""),
                r.get("cliente", ""),
                r.get("cpf", ""),
                r.get("cliente_id", ""),
                t.get("nome", ""),
                t.get("status_anterior", ""),
                t.get("status_novo", ""),
                r.get("data_recibo", ""),
                r.get("validade_crlv", ""),
                datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
            ])
        if not r.get("tarefas_atualizadas"):
            ws.append([
                data,
                r.get("proc_id", ""),
                r.get("placa", ""),
                r.get("cliente", ""),
                r.get("cpf", ""),
                r.get("cliente_id", ""),
                "Nenhuma",
                "-",
                "-",
                r.get("data_recibo", ""),
                r.get("validade_crlv", ""),
                datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
            ])

    wb.save(caminho)
    return caminho
