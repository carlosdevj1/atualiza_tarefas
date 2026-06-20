"""
Automacao KaizenCRM - Atualiza Tarefas.

Funcoes:
  - login()                   -> faz login no KaizenCRM
  - buscar_cliente_por_cpf()  -> pesquisa e abre o cadastro do cliente
  - processar_tarefas_cliente() -> atualiza tarefas do cliente
  - fechar_modal_se_aberto()  -> fecha modais abertos
"""

import re
import logging
from typing import Optional, List, Dict

from playwright.sync_api import Page

import config

logger = logging.getLogger("atualiza_tarefas")

# Status das tarefas no KaizenCRM
STATUS = {
    "EM_ABERTO": "1",
    "PARADO": "2",
    "ENTRADA": "3",
    "PROTOCOLADO": "4",
    "CONCLUIDO": "5",
    "INDEFERIDO": "6",
    "PENDENTE": "7",
    "ACAO_USUARIO": "8",
}


# ---------------------------------------------------------------------------
# Login
# ---------------------------------------------------------------------------

def login(page: Page) -> None:
    logger.info("KaizenCRM: acessando sistema...")
    page.goto(config.KAIZEN_URL, wait_until="domcontentloaded", timeout=30_000)
    page.wait_for_timeout(1_500)

    if page.locator('input[type="password"]').count() > 0:
        logger.info("KaizenCRM: tela de login detectada.")
        if config.KAIZEN_EMAIL and config.KAIZEN_SENHA:
            _preencher_login_kaizen(page)
        else:
            logger.info("KaizenCRM: aguardando login manual (120s)...")
            page.wait_for_selector('.navbar, #app, [class*="dashboard"]', timeout=120_000)
            logger.info("KaizenCRM: login manual concluido.")
    else:
        logger.info("KaizenCRM: ja autenticado.")


def _preencher_login_kaizen(page: Page) -> None:
    seletores_email = ['input[name="email"]', 'input[type="email"]', 'input[name="Email"]']
    seletores_senha = ['input[name="password"]', 'input[type="password"]']
    seletores_submit = ['button[type="submit"]', 'input[type="submit"]',
                        'button:has-text("Entrar")', 'button:has-text("Login")']

    for sel in seletores_email:
        if page.locator(sel).count() > 0:
            page.fill(sel, config.KAIZEN_EMAIL)
            break
    for sel in seletores_senha:
        if page.locator(sel).count() > 0:
            page.fill(sel, config.KAIZEN_SENHA)
            break
    for sel in seletores_submit:
        if page.locator(sel).count() > 0:
            page.click(sel)
            break

    page.wait_for_load_state("networkidle", timeout=30_000)
    logger.info("KaizenCRM: login automatico realizado.")


# ---------------------------------------------------------------------------
# Buscar cliente por CPF
# ---------------------------------------------------------------------------

def _formatar_cpf_cnpj(cpf: str) -> str:
    digitos = re.sub(r"\D", "", cpf)
    if len(digitos) == 11:
        return "{}.{}.{}-{}".format(digitos[:3], digitos[3:6], digitos[6:9], digitos[9:])
    elif len(digitos) == 14:
        return "{}.{}.{}/{}-{}".format(
            digitos[:2], digitos[2:5], digitos[5:8], digitos[8:12], digitos[12:]
        )
    return digitos


def fechar_modal_se_aberto(page: Page) -> None:
    if page.locator('.modal.show, [role="dialog"].show').count() == 0:
        return
    logger.debug("  Modal aberto detectado — fechando...")
    for sel in ['button[aria-label="Close"]', '.modal .close', '.btn-close',
                'button:has-text("Fechar")', '[data-dismiss="modal"]']:
        loc = page.locator(sel)
        if loc.count() > 0 and loc.first.is_visible():
            loc.first.click(force=True)
            page.wait_for_timeout(600)
            if page.locator('.modal.show').count() == 0:
                return
    page.evaluate("() => { const m = document.querySelector('.modal.show'); if(m) { const b = m.querySelector('[data-dismiss=modal]'); if(b) b.click(); } }")
    page.wait_for_timeout(600)
    if page.locator('.modal.show').count() > 0:
        page.keyboard.press("Escape")
        page.wait_for_timeout(600)


def buscar_cliente_por_cpf(page: Page, cpf: str) -> Optional[str]:
    digitos = re.sub(r"\D", "", cpf)
    formatado = _formatar_cpf_cnpj(cpf)
    logger.info("KaizenCRM: buscando CPF/CNPJ {} (formatado: {})...".format(digitos, formatado))

    fechar_modal_se_aberto(page)

    if config.KAIZEN_URL not in page.url:
        page.goto(config.KAIZEN_URL, wait_until="networkidle")

    seletores_busca = [
        'input[placeholder*="Pesquisar"]',
        'input[placeholder*="pesquisar"]',
        'input[placeholder*="Buscar"]',
        'input[placeholder*="buscar"]',
        'input[type="search"]',
        '#search-input',
        '.search-input input',
    ]

    campo = None
    for sel in seletores_busca:
        loc = page.locator(sel)
        if loc.count() > 0:
            campo = loc.first
            break

    if campo is None:
        logger.error("KaizenCRM: campo de busca nao encontrado.")
        return None

    for termo in [formatado, digitos]:
        campo.click()
        campo.click(click_count=3)
        campo.fill(termo)
        page.keyboard.press("Enter")
        page.wait_for_timeout(2_500)

        if "/cliente/" in page.url:
            logger.info("KaizenCRM: cliente aberto -> {}".format(page.url))
            return page.url

        resultados_seletores = [
            'table tbody tr td:first-child a',
            'tbody tr a',
            '.table-responsive tbody tr a',
            '.search-results a',
            '.autocomplete-results a',
            '[class*="result"] a',
            'ul.dropdown-menu a',
        ]
        for sel in resultados_seletores:
            loc = page.locator(sel)
            if loc.count() > 0:
                loc.first.click()
                page.wait_for_load_state("networkidle")
                logger.info("KaizenCRM: cliente aberto -> {}".format(page.url))
                return page.url

        campo.click(click_count=3)
        page.keyboard.press("Delete")
        page.wait_for_timeout(300)

    logger.warning("KaizenCRM: cliente com CPF/CNPJ {} nao encontrado.".format(formatado))
    return None


# ---------------------------------------------------------------------------
# Processar tarefas do cliente
# ---------------------------------------------------------------------------

def extrair_tarefas_do_acordeon(page: Page) -> List[dict]:
    """
    Extrai a lista de tarefas do acordeon #accordionRoot > .card-body.
    Retorna lista de dicts: {task_id, nome, status, status_texto}
    Nota: status eh inferido do texto visivel, nao do data-status (nao confiavel).
    """
    tarefas = page.evaluate("""
        () => {
            const container = document.querySelector('#accordionRoot > .card-body');
            if (!container) return [];
            const tarefas = [];
            const blocks = container.querySelectorAll('.timeline-block');
            blocks.forEach(block => {
                const nomeEl = block.querySelector('.text-muted.font-weight-bold');
                const nome = nomeEl ? nomeEl.innerText.trim() : '';
                const statusEl = block.querySelector('span.badge');
                const statusText = statusEl ? statusEl.innerText.trim().toUpperCase() : '';
                const linkEl = block.querySelector('a.open-modal');
                const url = linkEl ? linkEl.getAttribute('data-target') : '';
                const taskId = url ? url.split('/').pop() : '';
                // Mapeia texto visivel para codigo numerico
                let status = '';
                if (statusText.includes('ABERTO') || statusText === '') status = '1';
                else if (statusText.includes('PARADO')) status = '2';
                else if (statusText.includes('ENTRADA')) status = '3';
                else if (statusText.includes('PROTOCOLADO')) status = '4';
                else if (statusText.includes('CONCLUIDO')) status = '5';
                else if (statusText.includes('INDEFERIDO')) status = '6';
                else if (statusText.includes('PENDENTE')) status = '7';
                else if (statusText.includes('ACAO') || statusText.includes('USUARIO')) status = '8';
                else status = '1'; // default: em aberto
                if (nome && taskId) {
                    tarefas.push({task_id: taskId, nome: nome, status: status, status_texto: statusText});
                }
            });
            return tarefas;
        }
    """)
    return tarefas


def processar_tarefas_cliente(
    page: Page,
    dados_autodespa: dict,
    dados_rec: dict,
    dados_crlv_validade: str,
) -> dict:
    """
    Processa todas as tarefas do cliente:
    1. Primeiro emplacamento -> preencher campos + status 5 (Concluido)
    2. Isencao IPVA / Liberacao Rodizio -> status 3 (Entrada) se em aberto/parado
    Retorna dict com tarefas_atualizadas e erros.
    """
    resultado = {"tarefas_atualizadas": [], "erros": []}

    tarefas = extrair_tarefas_do_acordeon(page)
    logger.info("  Tarefas encontradas: {}".format(
        [(t["nome"], t["status_texto"]) for t in tarefas]))

    for tarefa in tarefas:
        nome = tarefa["nome"]
        status = tarefa["status"]
        task_id = tarefa["task_id"]

        # --- Primeiro Emplacamento: sempre concluir (status 5) ---
        if nome == "Primeiro emplacamento":
            if status == STATUS["CONCLUIDO"]:
                logger.info("  Primeiro emplacamento ja concluido — pulando.")
                continue

            logger.info("  Atualizando Primeiro emplacamento (task {}): status={} -> 5".format(task_id, status))
            ok = _atualizar_primeiro_emplacamento(page, nome, dados_autodespa, dados_rec, dados_crlv_validade)
            if ok:
                resultado["tarefas_atualizadas"].append({
                    "task_id": task_id, "nome": nome,
                    "status_anterior": status, "status_novo": STATUS["CONCLUIDO"]
                })
            else:
                resultado["erros"].append("Falha ao atualizar Primeiro emplacamento (task {})".format(task_id))

        # --- Isencao IPVA e Liberacao Rodizio: status 1 ou 2 -> 3 (Entrada) ---
        elif nome in ("Isenção IPVA", "Liberação Rodízio"):
            if status not in (STATUS["EM_ABERTO"], STATUS["PARADO"]):
                logger.info("  '{}': status atual '{}' — nao mexer.".format(nome, tarefa["status_texto"]))
                continue

            logger.info("  Atualizando '{}' (task {}): status={} -> 3 (Entrada)".format(nome, task_id, status))
            ok = _atualizar_para_entrada(page, nome)
            if ok:
                resultado["tarefas_atualizadas"].append({
                    "task_id": task_id, "nome": nome,
                    "status_anterior": status, "status_novo": STATUS["ENTRADA"]
                })
            else:
                resultado["erros"].append("Falha ao atualizar '{}' (task {})".format(nome, task_id))

    return resultado


def _atualizar_primeiro_emplacamento(
    page: Page,
    nome_tarefa: str,
    dados_autodespa: dict,
    dados_rec: dict,
    validade_crlv: str,
) -> bool:
    """Preenche todos os campos da tarefa Primeiro Emplacamento e conclui."""

    # Abrir modal da tarefa
    if not _abrir_tarefa(page, nome_tarefa):
        return False

    # Preencher campos
    data_hoje = _data_hoje_iso()
    data_inclusao = _converter_data_iso(dados_autodespa.get("data_inclusao", ""))
    data_entrega = _converter_data_iso(dados_autodespa.get("data_entrega", ""))
    data_emissao_rec = _converter_data_iso(dados_rec.get("data_emissao", ""))
    emissao_nfe = dados_autodespa.get("emissao_nfe", "")

    try:
        # Data de inicio do processo
        if data_inclusao:
            page.locator('input[name="started_at"]').fill(data_inclusao)
            page.wait_for_timeout(200)

        # Data de finalizacao (hoje)
        page.locator('input[name="closed_at"]').fill(data_hoje)
        page.wait_for_timeout(200)

        # Status para Concluido
        page.get_by_role("combobox").select_option(STATUS["CONCLUIDO"])
        page.wait_for_timeout(300)

        # Data emissao (REC.pdf)
        if data_emissao_rec:
            page.get_by_role("textbox", name="Data emissão").fill(data_emissao_rec)
            page.wait_for_timeout(200)

        # Data validade (CRLV)
        if validade_crlv:
            page.get_by_role("textbox", name="Data validade").fill(validade_crlv)
            page.wait_for_timeout(200)

        # Data Nota Fiscal
        if emissao_nfe:
            # Remove hora se presente (ex: "27/05/2026 00:00" -> "2026-05-27")
            nfe_limpa = emissao_nfe.split(" ")[0]
            nfe_iso = _converter_data_iso(nfe_limpa)
            try:
                page.get_by_role("textbox", name="Data Nota Fiscal").fill(nfe_iso)
                page.wait_for_timeout(200)
            except Exception:
                pass

        # Data saida (entrega)
        if data_entrega:
            page.get_by_role("textbox", name="Data saída").fill(data_entrega)
            page.wait_for_timeout(200)

        # Data entrada (inclusao)
        if data_inclusao:
            page.get_by_role("textbox", name="Data entrada").fill(data_inclusao)
            page.wait_for_timeout(200)

        # Salvar
        page.get_by_role("button", name="Salvar").click()
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(1_000)
        logger.info("  Primeiro emplacamento salvo com sucesso.")
        return True

    except Exception as e:
        logger.error("  Erro ao preencher Primeiro emplacamento: {}".format(e))
        return False


def _atualizar_para_entrada(page: Page, nome_tarefa: str) -> bool:
    """Abre a tarefa e altera status para Entrada (3)."""

    if not _abrir_tarefa(page, nome_tarefa):
        return False

    try:
        page.get_by_role("combobox").select_option(STATUS["ENTRADA"])
        page.wait_for_timeout(300)
        page.get_by_role("button", name="Salvar").click()
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(1_000)
        logger.info("  '{}' atualizado para Entrada com sucesso.".format(nome_tarefa))
        return True
    except Exception as e:
        logger.error("  Erro ao atualizar '{}' para Entrada: {}".format(nome_tarefa, e))
        return False


def _abrir_tarefa(page: Page, nome_tarefa: str) -> bool:
    """Clica no link da tarefa e aguarda o modal abrir."""
    try:
        link = page.get_by_role("link", name=nome_tarefa)
        if link.count() == 0:
            logger.warning("  Link da tarefa '{}' nao encontrado.".format(nome_tarefa))
            return False

        link.first.click()
        page.wait_for_timeout(1_000)

        # Confirma que o modal abriu
        heading = page.get_by_role("heading", name="{} -".format(nome_tarefa))
        try:
            heading.first.wait_for(state="visible", timeout=5_000)
        except Exception:
            logger.warning("  Modal da tarefa '{}' nao abriu.".format(nome_tarefa))
            return False

        return True
    except Exception as e:
        logger.warning("  Erro ao abrir tarefa '{}': {}".format(nome_tarefa, e))
        return False


# ---------------------------------------------------------------------------
# Helpers de data
# ---------------------------------------------------------------------------

def _data_hoje_iso() -> str:
    """Retorna data atual no formato YYYY-MM-DD."""
    from datetime import datetime
    return datetime.now().strftime("%Y-%m-%d")


def _converter_data_iso(data: str) -> str:
    """Converte DD/MM/YYYY -> YYYY-MM-DD. Retorna string vazia se invalido."""
    if not data:
        return ""
    partes = data.split("/")
    if len(partes) == 3:
        return "{}-{}-{}".format(partes[2], partes[1], partes[0])
    return data
