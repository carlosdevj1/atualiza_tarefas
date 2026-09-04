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
    "PLACA": "9",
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
                else if (statusText.includes('PLACA')) status = '9';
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
    placa: str = "",
    proc_id: str = "",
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

    # Conta quantos "Primeiro Emplacamento" existem (para diferenciar multiplos veiculos)
    total_primeiro_emplacamento = sum(1 for t in tarefas if t["nome"] == "Primeiro emplacamento")

    for tarefa in tarefas:
        nome = tarefa["nome"]
        status = tarefa["status"]
        task_id = tarefa["task_id"]

        # --- Primeiro Emplacamento: sempre abrir, verificar e preencher campos faltantes ---
        if nome == "Primeiro emplacamento":
            logger.info("  Verificando Primeiro emplacamento (task {})...".format(task_id))
            ok, foi_alterado = _verificar_e_preencher_primeiro_emplacamento(
                page, nome, dados_autodespa, dados_rec, dados_crlv_validade,
                placa, proc_id, total_primeiro_emplacamento
            )
            if ok and foi_alterado:
                resultado["tarefas_atualizadas"].append({
                    "task_id": task_id, "nome": nome,
                    "status_anterior": status, "status_novo": STATUS["PLACA"]
                })
                logger.info("  Primeiro emplacamento atualizado com sucesso (status -> Placa 9).")
            elif ok:
                logger.info("  Primeiro emplacamento ja estava correto — nenhuma alteracao necessaria.")
            else:
                resultado["erros"].append("Falha ao verificar Primeiro emplacamento (task {})".format(task_id))

            # Garante que o modal fechou antes de processar a proxima tarefa
            fechar_modal_se_aberto(page)
            page.wait_for_timeout(300)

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

            fechar_modal_se_aberto(page)
            page.wait_for_timeout(300)

    return resultado


def _verificar_e_preencher_primeiro_emplacamento(
    page: Page,
    nome_tarefa: str,
    dados_autodespa: dict,
    dados_rec: dict,
    validade_crlv: str,
    placa: str = "",
    proc_id: str = "",
    total_primeiro_emplacamento: int = 1,
) -> tuple:
    """
    Abre a tarefa, verifica campos vazios, preenche apenas os faltantes.
    Define status 5 (Concluido) se necessario.
    Retorna (ok: bool, foi_alterado: bool).
    """
    if not _abrir_tarefa(page, nome_tarefa):
        return False, False

    # Verifica se a placa do Motivo atual bate (evita atualizar tarefa de outro veiculo)
    if placa:
        try:
            loc = page.locator("textarea")
            if loc.count() > 0:
                motivo_atual = loc.first.input_value().strip()
                if motivo_atual:
                    if placa.upper() not in motivo_atual.upper():
                        # Fecha o modal — tarefa pertence a outro veiculo
                        fechar_modal_se_aberto(page)
                        return True, False
                else:
                    # Motivo vazio: se for o unico Primeiro Emplacamento, atualiza
                    # Se houver mais de um, pula (aguarda o correto ser identificado)
                    if total_primeiro_emplacamento > 1:
                        fechar_modal_se_aberto(page)
                        logger.info("  Motivo vazio + multiplos emplacamentos — pulando ate identificar.")
                        return True, False
        except Exception:
            pass

    data_hoje = _data_hoje_iso()
    data_inclusao = _converter_data_iso(dados_autodespa.get("data_inclusao", ""))
    data_entrega = _converter_data_iso(dados_autodespa.get("data_entrega", ""))
    data_emissao_rec = _converter_data_iso(dados_rec.get("data_emissao", ""))
    emissao_nfe = dados_autodespa.get("emissao_nfe", "")
    if emissao_nfe:
        emissao_nfe = _converter_data_iso(emissao_nfe.split(" ")[0])

    foi_alterado = False

    try:
        # Data de inicio (started_at)
        if data_inclusao:
            try:
                valor = page.locator('input[name="started_at"]').input_value()
                if not valor:
                    page.locator('input[name="started_at"]').fill(data_inclusao)
                    foi_alterado = True
            except Exception:
                pass

        # Data de finalizacao (closed_at)
        try:
            valor = page.locator('input[name="closed_at"]').input_value()
            if not valor:
                page.locator('input[name="closed_at"]').fill(data_hoje)
                foi_alterado = True
        except Exception:
            pass

        # Data emissao
        if data_emissao_rec:
            try:
                valor = page.get_by_role("textbox", name="Data emissão").input_value()
                if not valor:
                    page.get_by_role("textbox", name="Data emissão").fill(data_emissao_rec)
                    foi_alterado = True
            except Exception:
                pass

        # Data validade
        if validade_crlv:
            try:
                valor = page.get_by_role("textbox", name="Data validade").input_value()
                if not valor:
                    page.get_by_role("textbox", name="Data validade").fill(validade_crlv)
                    foi_alterado = True
            except Exception:
                pass

        # Data Nota Fiscal
        if emissao_nfe:
            try:
                valor = page.get_by_role("textbox", name="Data Nota Fiscal").input_value()
                if not valor:
                    page.get_by_role("textbox", name="Data Nota Fiscal").fill(emissao_nfe)
                    foi_alterado = True
            except Exception:
                pass

        # Data saida (entrega)
        if data_entrega:
            try:
                valor = page.get_by_role("textbox", name="Data saída").input_value()
                if not valor:
                    page.get_by_role("textbox", name="Data saída").fill(data_entrega)
                    foi_alterado = True
            except Exception:
                pass

        # Data entrada (inclusao)
        if data_inclusao:
            try:
                valor = page.get_by_role("textbox", name="Data entrada").input_value()
                if not valor:
                    page.get_by_role("textbox", name="Data entrada").fill(data_inclusao)
                    foi_alterado = True
            except Exception:
                pass

        # Status: sempre garantir Placa (9) ao entregar os documentos
        select_status = page.locator(".modal.show select:visible").first
        select_status.wait_for(state="visible", timeout=10_000)
        select_status.select_option(STATUS["PLACA"])
        foi_alterado = True

        # Motivo: Placa + ID Autodespa
        try:
            motivo = "Placa [{}], Autodespa [{}]".format(placa or "", proc_id or "")
            loc = page.locator("textarea")
            if loc.count() > 0:
                loc.first.fill(motivo, force=True)
                page.wait_for_timeout(200)
                foi_alterado = True
        except Exception:
            pass

        # Salvar
        page.get_by_role("button", name="Salvar").click()
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(1_000)
        return True, foi_alterado

    except Exception as e:
        logger.error("  Erro ao verificar/preencher Primeiro emplacamento: {}".format(e))
        return False, False


def _atualizar_para_entrada(page: Page, nome_tarefa: str) -> bool:
    """Abre a tarefa e altera status para Entrada (3)."""

    if not _abrir_tarefa(page, nome_tarefa):
        return False

    try:
        select_status = page.locator(".modal.show select:visible").first
        select_status.wait_for(state="visible", timeout=10_000)
        select_status.select_option(STATUS["ENTRADA"])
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
        # Localiza o link via CSS (mesmo seletor usado por extrair_tarefas_do_acordeon),
        # em vez de get_by_role("link", ...) que depende da arvore de acessibilidade.
        link = page.locator(".timeline-block a.open-modal").filter(has_text=nome_tarefa)
        if link.count() == 0:
            # Fallback: role link por nome
            link = page.get_by_role("link", name=nome_tarefa)
        if link.count() == 0:
            logger.warning("  Link da tarefa '{}' nao encontrado.".format(nome_tarefa))
            return False

        link.first.click(timeout=10_000)
        page.wait_for_timeout(1_000)

        # Confirma que o modal abriu — heading tolerante a traco/travesao e maiusculas
        modal_abriu = _modal_de_tarefa_aberto(page, nome_tarefa)
        if not modal_abriu:
            logger.warning("  Modal da tarefa '{}' nao abriu.".format(nome_tarefa))
            return False

        return True
    except Exception as e:
        logger.warning("  Erro ao abrir tarefa '{}': {}".format(nome_tarefa, e))
        return False


def _modal_de_tarefa_aberto(page: Page, nome_tarefa: str) -> bool:
    """Verifica se o modal da tarefa abriu, tolerando variacoes no heading."""
    nome = re.escape(nome_tarefa)
    # Heading pode ser "Primeiro emplacamento -", "Primeiro emplacamento —",
    # "Primeiro emplacamento" ou conter o nome em maiusculas.
    for pattern in [
        re.compile(r"{}[\s]*[-–—:]?".format(nome), re.IGNORECASE),
        re.compile(r"{}".format(nome), re.IGNORECASE),
    ]:
        heading = page.get_by_role("heading", name=pattern)
        if heading.count() > 0:
            try:
                heading.first.wait_for(state="visible", timeout=10_000)
                return True
            except Exception:
                pass

    # Fallback CSS: modal aberto contendo o nome da tarefa
    try:
        modal = page.locator('.modal.show [role="heading"], .modal.show h5, .modal.show h4, .modal.show h3')
        for idx in range(modal.count()):
            if nome_tarefa.lower() in (modal.nth(idx).inner_text() or "").lower():
                return True
    except Exception:
        pass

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
