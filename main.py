"""
Automação — Atualiza Tarefas (AutoDespa → KaizenCRM)
=====================================================

Fluxo:
  1. Filtra clientes "Entregue" no AutoDespa
  2. Para cada processo novo:
     a. Abre o processo, extrai placa, datas, NFe
     b. Baixa REC.pdf e CRLV.pdf
     c. Parseia REC (data emissao) e CRLV (validade)
  3. No KaizenCRM, busca o cliente pelo CPF
  4. Processa tarefas: Primeiro Emplacamento → Concluido, IPVA/Rodizio → Entrada
  5. Exporta Excel diario e salva checkpoint

Como executar:
  python main.py
"""

import sys
import time
import logging
import os
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional

from playwright.sync_api import sync_playwright, Browser, Page, BrowserContext

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))

import config
from src.utils import configurar_log, carregar_checkpoint, marcar_concluido, data_hoje, exportar_relatorio_diario
from src.autodespa import (
    login as ad_login,
    filtrar_entregues,
    coletar_processos,
    abrir_processo,
    baixar_rec_pdf,
    extrair_datas_processo,
    _clicar_aba,
)
from src.kaizencrm import (
    login as crm_login,
    buscar_cliente_por_cpf,
    processar_tarefas_cliente,
    fechar_modal_se_aberto,
)
from src.pdf_parser import parse_rec_data, parse_crlv_validade, parse_crlv_data_emissao

logger = logging.getLogger("atualiza_tarefas")


@dataclass
class ResultadoProcesso:
    proc_id: str
    placa: str = ""
    cpf: str = ""
    cliente: str = ""
    cliente_id: str = ""
    validade_crlv: str = ""
    data_recibo: str = ""
    tarefas_atualizadas: list = field(default_factory=list)
    erros: list = field(default_factory=list)
    pulado: bool = False
    motivo_pulo: str = ""

    def resumo(self) -> str:
        if self.pulado:
            return "[PULADO] {} ({}) — {}".format(self.proc_id, self.placa, self.motivo_pulo)
        if not self.tarefas_atualizadas:
            return "[OK] {} ({}) — nenhuma tarefa pendente".format(self.proc_id, self.placa)
        nomes = [t["nome"] for t in self.tarefas_atualizadas]
        return "[OK] {} ({}) — tarefas: {}".format(self.proc_id, self.placa, ", ".join(nomes))


def processar_cliente(
    page_ad: Page,
    page_crm: Page,
    processo: dict,
    resultado: ResultadoProcesso,
) -> None:
    proc_id = processo["id"]
    cpf = processo["cpf"]
    placa = processo.get("placa", "").strip()

    resultado.cpf = cpf
    resultado.cliente = processo.get("cliente", "")
    resultado.placa = placa

    logger.info("── Processo {} | {} | CPF: {}".format(proc_id, resultado.cliente, cpf))

    # ------------------------------------------------------------------
    # ETAPA 1 — AutoDespa: abrir processo e extrair dados
    # ------------------------------------------------------------------
    abrir_processo(page_ad, proc_id)

    if not placa:
        resultado.pulado = True
        resultado.motivo_pulo = "Placa nao encontrada na tabela"
        return

    # Extrair datas do Autodespa
    # data_inclusao: ja vem da tabela (coletar_processos)
    # data_entrega: extraida do campo status "Entregue\nDD/MM/YYYY HH:MM"
    # emissao_nfe: extraida do textbox na pagina do processo
    status_raw = processo.get("status", "")
    data_entrega = ""
    if status_raw.startswith("Entregue"):
        partes = status_raw.split("\n")
        if len(partes) >= 2:
            data_entrega = partes[1].split(" ")[0] if partes[1] else ""

    dados_autodespa = {
        "data_inclusao": processo.get("dataInclusao", "").split(" ")[0] if processo.get("dataInclusao") else "",
        "data_entrega": data_entrega,
        "emissao_nfe": "",
    }

    # Emissao NFe do processo aberto
    extra = extrair_datas_processo(page_ad, proc_id)
    if extra.get("emissao_nfe"):
        dados_autodespa["emissao_nfe"] = extra["emissao_nfe"]

    logger.info("  Dados extraidos: inclusao='{}', entrega='{}', nfe='{}'".format(
        dados_autodespa["data_inclusao"], dados_autodespa["data_entrega"], dados_autodespa["emissao_nfe"]))

    # Baixar REC.pdf
    caminho_rec = baixar_rec_pdf(page_ad, placa)
    if not caminho_rec:
        resultado.erros.append("REC.pdf nao encontrado")
        return

    # Parse REC.pdf
    dados_rec = parse_rec_data(caminho_rec)

    # Baixar CRLV.pdf para extrair validade e data de emissao
    validade_crlv = ""
    # Tenta baixar o CRLV (arquivo com nome da placa sem sufixo)
    caminho_crlv = baixar_pdf_por_nome(page_ad, placa, "{}.pdf".format(placa))
    if caminho_crlv:
        validade_crlv = parse_crlv_validade(caminho_crlv)
        # Substitui data_emissao do REC pela data do CRLV
        data_crlv = parse_crlv_data_emissao(caminho_crlv)
        if data_crlv:
            dados_rec["data_emissao"] = data_crlv
            logger.info("  Data emissao do CRLV: '{}'".format(data_crlv))

    logger.info("  CRLV validade extraida: '{}'".format(validade_crlv or "vazia"))

    resultado.validade_crlv = validade_crlv
    resultado.data_recibo = dados_rec.get("data_emissao", "")

    # Limpar PDFs
    for caminho in [caminho_rec, caminho_crlv]:
        if caminho:
            try:
                Path(caminho).unlink(missing_ok=True)
            except Exception:
                pass

    # ------------------------------------------------------------------
    # ETAPA 2 — KaizenCRM: processar tarefas
    # ------------------------------------------------------------------
    cliente_url = buscar_cliente_por_cpf(page_crm, cpf)
    if not cliente_url:
        resultado.erros.append("Cliente CPF {} nao encontrado".format(cpf))
        return

    # Extrai o ID do cliente da URL (ex: /cliente/16331 -> 16331)
    cliente_id = ""
    try:
        cliente_id = cliente_url.rstrip("/").split("/")[-1]
    except Exception:
        pass
    resultado.cliente_id = cliente_id

    resultado_tarefas = processar_tarefas_cliente(
        page=page_crm,
        dados_autodespa=dados_autodespa,
        dados_rec=dados_rec,
        dados_crlv_validade=validade_crlv,
        placa=placa,
        proc_id=proc_id,
    )
    resultado.tarefas_atualizadas = resultado_tarefas.get("tarefas_atualizadas", [])
    for e in resultado_tarefas.get("erros", []):
        resultado.erros.append(e)


def baixar_pdf_por_nome(page: Page, placa: str, nome_arquivo: str) -> Optional[str]:
    """Baixa um PDF da aba Documentos Prontos pelo nome do arquivo (aba ja deve estar ativa)."""
    try:
        page.wait_for_selector("#tblDocumentosProntos", timeout=10_000)
        page.wait_for_timeout(500)
    except Exception:
        _clicar_aba(page, "Documentos Prontos")

    pasta_destino = Path(config.PASTA_PDFS)
    pasta_destino.mkdir(parents=True, exist_ok=True)
    caminho_pdf = str(pasta_destino / nome_arquivo)

    if os.path.exists(caminho_pdf):
        return caminho_pdf

    # Buscar linha pelo nome
    encontrado = page.evaluate("""
        (nome) => {
            const rows = document.querySelectorAll('#tblDocumentosProntos tbody tr');
            for (const row of rows) {
                const txt = (row.innerText || '').toUpperCase();
                if (txt.includes(nome.toUpperCase())) {
                    const btn = row.querySelector('a, button');
                    if (btn) { btn.click(); return true; }
                }
            }
            return false;
        }
    """, nome_arquivo)

    if not encontrado:
        return None

    # Aguardar iframe
    pdf_url = ""
    for _ in range(10):
        page.wait_for_timeout(500)
        pdf_url = page.evaluate("""
            () => {
                const iframe = document.getElementById('iframePdf');
                const src = iframe ? (iframe.src || '') : '';
                return (src && src.startsWith('http')) ? src : '';
            }
        """)
        if pdf_url:
            break

    if not pdf_url:
        return None

    try:
        response = page.request.get(pdf_url, timeout=30_000)
        if response.ok and "pdf" in response.headers.get("content-type", ""):
            with open(caminho_pdf, "wb") as f:
                f.write(response.body())
            return caminho_pdf
    except Exception:
        pass

    return None


# ---------------------------------------------------------------------------
# Orquestrador principal
# ---------------------------------------------------------------------------

def main() -> None:
    logger = configurar_log()
    logger.info("=" * 60)
    logger.info("Automação Atualiza Tarefas — INICIANDO")
    logger.info("Data: {} | Limite: {} processos".format(data_hoje(), config.LIMITE_PROCESSOS))
    logger.info("=" * 60)

    checkpoint = carregar_checkpoint()
    resultados: list[ResultadoProcesso] = []

    with sync_playwright() as pw:
        browser: Browser = pw.chromium.launch(headless=not config.MODO_VISIVEL)

        ctx_ad: BrowserContext = browser.new_context(
            viewport={"width": 1366, "height": 768},
            accept_downloads=True,
        )
        page_ad: Page = ctx_ad.new_page()

        ctx_crm: BrowserContext = browser.new_context(
            viewport={"width": 1366, "height": 768},
        )
        page_crm: Page = ctx_crm.new_page()

        try:
            ad_login(page_ad)
            crm_login(page_crm)

            filtrar_entregues(page_ad)

            todos = coletar_processos(page_ad, limite=50)
            processos = [p for p in todos if str(p["id"]) not in checkpoint]
            processos = processos[:config.LIMITE_PROCESSOS]

            ja_no_checkpoint = len(todos) - len([p for p in todos if str(p["id"]) not in checkpoint])
            logger.info("{} encontrados | {} ja no checkpoint | {} para processar.".format(
                len(todos), ja_no_checkpoint, len(processos)))

            if not processos:
                logger.warning("Nenhum processo novo encontrado.")
                return

            for i, processo in enumerate(processos, 1):
                proc_id = processo["id"]
                logger.info("\n" + "─" * 50)
                logger.info("[{}/{}] Processo {}".format(i, len(processos), proc_id))

                resultado = ResultadoProcesso(proc_id=proc_id)

                try:
                    processar_cliente(page_ad, page_crm, processo, resultado)
                except Exception as e:
                    msg = "Erro inesperado no processo {}: {}".format(proc_id, e)
                    logger.error(msg, exc_info=True)
                    resultado.erros.append(msg)

                resultados.append(resultado)

                if not resultado.erros and not resultado.pulado:
                    marcar_concluido(checkpoint, proc_id, {
                        "placa": resultado.placa,
                        "cliente": resultado.cliente,
                        "cpf": resultado.cpf,
                    })

                fechar_modal_se_aberto(page_crm)
                time.sleep(1.5)

        finally:
            ctx_ad.close()
            ctx_crm.close()
            browser.close()

    # ── Relatório final ────────────────────────────────────────────────
    _imprimir_relatorio(resultados)

    # ── Exportar Excel ─────────────────────────────────────────────────
    pasta_relatorios = str(Path(__file__).parent.parent / "relatorios")
    caminho_excel = exportar_relatorio_diario(
        [{"proc_id": r.proc_id, "placa": r.placa, "cliente": r.cliente,
          "cpf": r.cpf, "cliente_id": r.cliente_id, "tarefas_atualizadas": r.tarefas_atualizadas,
          "validade_crlv": r.validade_crlv,
          "data_recibo": r.data_recibo}
         for r in resultados if r.tarefas_atualizadas],
        pasta=pasta_relatorios
    )
    if caminho_excel:
        logger.info("Excel exportado: {}".format(caminho_excel))


def _imprimir_relatorio(resultados: list[ResultadoProcesso]) -> None:
    logger.info("\n" + "=" * 60)
    logger.info("RELATORIO FINAL")
    logger.info("=" * 60)

    ok = [r for r in resultados if not r.pulado and not r.erros]
    pulados = [r for r in resultados if r.pulado]
    erros = [r for r in resultados if r.erros]

    logger.info("Total processados: {}".format(len(resultados)))
    logger.info("  Concluidos:    {}".format(len(ok)))
    logger.info("  Pulados:       {}".format(len(pulados)))
    logger.info("  Com erros:     {}".format(len(erros)))
    logger.info("")

    for r in resultados:
        logger.info(r.resumo())
        if r.erros:
            for e in r.erros:
                logger.warning("    ⚠ {}".format(e))

    logger.info("=" * 60)


if __name__ == "__main__":
    main()
