"""
Parser do REC.pdf do AutoDespa.

Extrai TODOS os itens da tabela de servicos do recibo:
  - HONORARIOS DESP            -> campo honorarios
  - PRIMEIRO EMPLACAMENTO-TAXA -> campo taxa
  - IPVA                       -> campo ipva
  - Qualquer outro item        -> lista extras
"""

import re
import logging
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger("anexa_documentos")


@dataclass
class ItemExtra:
    descricao_pdf: str
    valor: float


@dataclass
class ReciboParsed:
    honorarios: float = 0.0
    taxa: float = 0.0
    ipva: float = 0.0
    total: float = 0.0
    extras: list = field(default_factory=list)
    texto_bruto: str = ""
    erros: list = field(default_factory=list)

    @property
    def consolidado(self):
        return self.honorarios + self.taxa

    @property
    def tem_ipva(self):
        return self.ipva > 0.0

    def resumo(self):
        linhas = [
            "  Honorarios:  R$ {:.2f}".format(self.honorarios),
            "  Taxa:        R$ {:.2f}".format(self.taxa),
            "  IPVA:        R$ {:.2f}".format(self.ipva),
            "  Consolidado: R$ {:.2f}".format(self.consolidado),
        ]
        for ex in self.extras:
            linhas.append("  Extra [{}]: R$ {:.2f}".format(ex.descricao_pdf, ex.valor))
        if self.total > 0:
            linhas.append("  Total recibo: R$ {:.2f}".format(self.total))
        return "\n".join(linhas)


# Prefixos dos itens conhecidos (excluidos da lista de extras)
_CONHECIDOS = [
    "HONORAR", "PRIMEIRO EMPLACAMENT", "EMPLACAMENT", "IPVA",
    "TOTAL", "VALOR RESTANTE", "SERVICO", "DI -", "OBS", "SP", "FIDEL",
]


def _e_item_conhecido(texto):
    t = texto.upper().strip()
    return any(t.startswith(p) for p in _CONHECIDOS)


def _br_para_float(texto):
    limpo = re.sub(r"[R$\s]", "", texto)
    limpo = limpo.replace(".", "").replace(",", ".")
    try:
        return float(limpo)
    except ValueError:
        return 0.0


_LINHA_ITEM = re.compile(
    r"^([A-Z][A-Z0-9\s/\-\.]{3,}?)\s+([\d]{1,3}(?:\.\d{3})*,\d{2})\s*$",
    re.MULTILINE
)
_PAT_HONORARIOS = re.compile(r"HONORARIOS?\s+DESP[^\n]*?([\d.,]+)", re.IGNORECASE)
_PAT_TAXA       = re.compile(r"PRIMEIRO\s+EMPLACAMENTO[\s\-]+\s*TAXA[^\n]*?([\d.,]+)", re.IGNORECASE)
_PAT_TAXA2      = re.compile(r"EMPLACAMENTO[\s\-]+TAXA[^\n]*?([\d.,]+)", re.IGNORECASE)
_PAT_IPVA       = re.compile(r"^IPVA\s+([\d.,]+)", re.IGNORECASE | re.MULTILINE)
_PAT_TOTAL      = re.compile(r"TOTAL\s+DOS\s+SERVI[CÇ]OS\s*[:\.]?\s*([\d.,]+)", re.IGNORECASE)


def parse_rec_pdf(caminho_pdf):
    resultado = ReciboParsed()
    caminho = Path(caminho_pdf)

    if not caminho.exists():
        resultado.erros.append("Arquivo nao encontrado: {}".format(caminho_pdf))
        logger.error("PDF nao encontrado: {}".format(caminho_pdf))
        return resultado

    try:
        import pdfplumber
    except ImportError:
        resultado.erros.append("pdfplumber nao instalado. Execute: pip install pdfplumber")
        return resultado

    texto = ""
    try:
        with pdfplumber.open(str(caminho)) as pdf:
            for page in pdf.pages:
                t = page.extract_text()
                if t:
                    texto += t + "\n"
    except Exception as e:
        resultado.erros.append("Erro ao ler PDF: {}".format(e))
        logger.error("Erro lendo {}: {}".format(caminho_pdf, e))
        return resultado

    resultado.texto_bruto = texto
    logger.debug("Texto extraido ({} chars):\n{}".format(len(texto), texto[:800]))

    texto_upper = texto.upper()

    # --- 1. Itens conhecidos ---
    m = _PAT_HONORARIOS.search(texto_upper)
    if m:
        v = _br_para_float(m.group(1))
        if v > 0:
            resultado.honorarios = v

    for pat in (_PAT_TAXA, _PAT_TAXA2):
        m = pat.search(texto_upper)
        if m:
            v = _br_para_float(m.group(1))
            if v > 0:
                resultado.taxa = v
                break

    m = _PAT_IPVA.search(texto_upper)
    if m:
        v = _br_para_float(m.group(1))
        if v > 0:
            resultado.ipva = v

    m = _PAT_TOTAL.search(texto_upper)
    if m:
        resultado.total = _br_para_float(m.group(1))

    # --- 2. Varrer todos os itens da tabela para capturar extras ---
    vistos = set()

    for match in _LINHA_ITEM.finditer(texto_upper):
        descricao = match.group(1).strip()
        valor_str = match.group(2).strip()

        if _e_item_conhecido(descricao):
            continue

        chave = descricao.upper()
        if chave in vistos:
            continue

        valor = _br_para_float(valor_str)
        if valor <= 0:
            continue

        vistos.add(chave)
        desc_formatada = descricao.title()
        resultado.extras.append(ItemExtra(descricao_pdf=desc_formatada, valor=valor))
        logger.info("  Item extra: '{}' = R$ {:.2f}".format(desc_formatada, valor))

    # --- 3. Verificar gap entre total do recibo e soma dos itens capturados ---
    if resultado.total > 0:
        soma_capturada = resultado.consolidado + resultado.ipva + sum(ex.valor for ex in resultado.extras)
        gap = round(resultado.total - soma_capturada, 2)
        if abs(gap) > 0.01:
            logger.warning(
                "  Gap detectado: Total R${:.2f} | Capturado R${:.2f} | "
                "Diferenca R${:.2f} — item nao identificado no PDF!".format(
                    resultado.total, soma_capturada, gap
                )
            )

    # --- 4. Alerta se nada foi extraido ---
    if resultado.honorarios == 0 and resultado.taxa == 0 and not resultado.extras:
        msg = "Nenhum valor reconhecido no PDF."
        resultado.erros.append(msg)
        logger.warning(msg)

    return resultado


# ---------------------------------------------------------------------------
# Parsers para anexa_documentos
# ---------------------------------------------------------------------------

_PAT_DATA_RECIBO = re.compile(
    r"Data\s+(?:do\s+)?Recibo\s*[:\.]?\s*(\d{1,2}/\d{1,2}/\d{2,4})",
    re.IGNORECASE
)

_PAT_PLACA = re.compile(
    r"Placa\s*[:\.]?\s*([A-Z]{3}\d[A-Z]\d{2})",
    re.IGNORECASE
)


def parse_rec_data(caminho_pdf: str) -> dict:
    """
    Extrai data de emissao e placa do REC.pdf.
    Retorna dict com 'data_emissao' (DD/MM/AAAA) e 'placa'.
    """
    resultado = {"data_emissao": "", "placa": ""}

    try:
        import pdfplumber
    except ImportError:
        return resultado

    caminho = Path(caminho_pdf)
    if not caminho.exists():
        return resultado

    texto = ""
    try:
        with pdfplumber.open(str(caminho)) as pdf:
            for page in pdf.pages:
                t = page.extract_text()
                if t:
                    texto += t + "\n"
    except Exception:
        return resultado

    logger.debug("  REC texto (500 chars): {}".format(texto[:500]))
    logger.info("  REC texto completo ({}) chars para debug:\n{}".format(len(texto), texto))

    m = _PAT_DATA_RECIBO.search(texto)
    if m:
        resultado["data_emissao"] = m.group(1).strip()

    m = _PAT_PLACA.search(texto)
    if m:
        resultado["placa"] = m.group(1).strip()

    logger.info("  REC parse: data='{}', placa='{}'".format(
        resultado["data_emissao"], resultado["placa"]))
    return resultado


def parse_crlv(caminho_pdf: str) -> dict:
    """
    Extrai dados do CRLV (exercicio, marca, modelo, placa, renavam).
    Retorna dict com essas chaves.
    """
    resultado = {
        "exercicio": "",
        "marca": "",
        "modelo": "",
        "placa": "",
        "renavam": "",
    }

    try:
        import pdfplumber
    except ImportError:
        return resultado

    caminho = Path(caminho_pdf)
    if not caminho.exists():
        return resultado

    texto = ""
    try:
        with pdfplumber.open(str(caminho)) as pdf:
            for page in pdf.pages:
                t = page.extract_text()
                if t:
                    texto += t + "\n"
    except Exception:
        return resultado

    logger.debug("  CRLV texto bruto (1000 chars):\n{}".format(texto[:1000]))

    texto_upper = texto.upper()

    # RENAVAM: CODIGO RENAVAM \n NUMERO
    m = re.search(r"C[OÓ]DIGO\s+RENAVAM\s*\n\s*(\d{9,11})", texto_upper)
    if m:
        resultado["renavam"] = m.group(1).strip()

    # PLACA + EXERCICIO: "PLACA EXERCICIO \n XXX0000 2026"
    m = re.search(r"PLACA\s+EXERC[IÍ]CIO\s*\n\s*([A-Z]{3}\d[A-Z]\d{2})\s+(\d{4})", texto_upper)
    if m:
        resultado["placa"] = m.group(1).strip()
        resultado["exercicio"] = m.group(2).strip()

    # MARCA / MODELO: "MARCA / MODELO / VERSAO \n CHEV/TRACKER T A DADOS ..."
    m = re.search(r"MARCA\s*/\s*MODELO\s*/\s*VERS[AÃ]O[^\n]*\n\s*([^\n]+)", texto_upper)
    if m:
        linha = m.group(1).strip()
        # Remove sufixos comuns apos o modelo (DADOS, DPVAT, ASSINADO, etc.)
        linha = re.split(r"\s{2,}|\s+DADOS\b|\s+DPVAT\b|\s+ASSINADO\b", linha)[0]
        partes = linha.split("/")
        if len(partes) >= 2:
            resultado["marca"] = partes[0].strip()
            resultado["modelo"] = partes[1].strip()

    logger.info("  CRLV parse: exercicio='{}', marca='{}', modelo='{}', placa='{}', renavam='{}'".format(
        resultado["exercicio"], resultado["marca"], resultado["modelo"],
        resultado["placa"], resultado["renavam"]))
    return resultado


def extrair_texto_pdf(caminho_pdf: str) -> str:
    """Extrai e loga o texto de qualquer PDF. Retorna o texto bruto."""
    try:
        import pdfplumber
    except ImportError:
        return ""

    caminho = Path(caminho_pdf)
    if not caminho.exists():
        return ""

    texto = ""
    try:
        with pdfplumber.open(str(caminho)) as pdf:
            for page in pdf.pages:
                t = page.extract_text()
                if t:
                    texto += t + "\n"
    except Exception:
        return ""

    nome = caminho.name
    logger.info("  PDF texto [{}] ({} chars):\n{}".format(nome, len(texto), texto))
    return texto


def detectar_crlv(texto: str) -> bool:
    """Detecta se o texto extraido parece ser de um CRLV."""
    indicadores = [
        "CERTIFICADO DE REGISTRO",
        "LICENCIAMENTO",
        "CRLV",
        "CRV",
        "REGISTRO DE VEICULO",
        "CERTIFICADO DE LICENCIAMENTO",
    ]
    texto_upper = texto.upper()
    return any(ind in texto_upper for ind in indicadores)


def parse_crlv_validade(caminho_pdf: str) -> str:
    """
    Extrai data de validade do beneficio tributario do CRLV.
    Padroes: 'BENEF. TRIBUTARIO DD/MM/YYYY' ou 'ISENTO DE IPI DD-MM-YYYY'.
    Retorna string vazia se nao encontrado ou se 'SEM OBSERVAÇÕES'.
    """
    try:
        import pdfplumber
    except ImportError:
        return ""

    caminho = Path(caminho_pdf)
    if not caminho.exists():
        return ""

    texto = ""
    try:
        with pdfplumber.open(str(caminho)) as pdf:
            for page in pdf.pages:
                t = page.extract_text()
                if t:
                    texto += t + "\n"
    except Exception:
        return ""

    texto_upper = texto.upper()

    # Se tem "SEM OBSERVAÇÕES", retorna vazio
    if "SEM OBSERVAÇÕES" in texto_upper:
        return ""

    # Padrao 1: BENEF. TRIBUTARIO DD/MM/YYYY
    m = re.search(r"BENEF\.?\s*TRIBUTARIO\s+(\d{2}/\d{2}/\d{4})", texto_upper)
    if m:
        data = m.group(1).strip()
        partes = data.split("/")
        if len(partes) == 3:
            return "{}-{}-{}".format(partes[2], partes[1], partes[0])

    # Padrao 2: ISENTO DE IPI DD-MM-YYYY
    m = re.search(r"ISENTO\s+DE\s+IPI\s+(\d{2}-\d{2}-\d{4})", texto_upper)
    if m:
        data = m.group(1).strip()
        partes = data.split("-")
        if len(partes) == 3:
            return "{}-{}-{}".format(partes[2], partes[1], partes[0])

    return ""


def parse_crlv_data_emissao(caminho_pdf: str) -> str:
    """
    Extrai a data de emissao do documento CRLV.
    Ex: 'Documento emitido por DETRAN SP (...) em 12/06/2026 às 11:42:58.'
    Retorna 'DD/MM/YYYY' ou ''.
    """
    try:
        import pdfplumber
    except ImportError:
        return ""

    caminho = Path(caminho_pdf)
    if not caminho.exists():
        return ""

    texto = ""
    try:
        with pdfplumber.open(str(caminho)) as pdf:
            for page in pdf.pages:
                t = page.extract_text()
                if t:
                    texto += t + "\n"
    except Exception:
        return ""

    m = re.search(r"emitido\s+por\s+DETRAN[^\n]*?\bem\s+(\d{2}/\d{2}/\d{4})", texto, re.IGNORECASE)
    if m:
        return m.group(1).strip()

    return ""
