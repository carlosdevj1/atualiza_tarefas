"""
Automacao AutoDespa - Atualiza Tarefas.

Funcoes:
  - login()                 -> faz login no sistema
  - filtrar_entregues()     -> aplica filtro Status = Entregue
  - coletar_processos()     -> le tabela #tblReservas
  - abrir_processo()        -> navega para /ReservaPlaca?{ID}
  - extrair_datas_processo()-> extrai datas de inclusao, entrega e NFe
  - baixar_rec_pdf()        -> baixa o {PLACA} REC.pdf
"""

import os
import re
import logging
from pathlib import Path
from typing import Optional

from playwright.sync_api import Page

import config

logger = logging.getLogger("atualiza_tarefas")


# ---------------------------------------------------------------------------
# Login
# ---------------------------------------------------------------------------

def login(page: Page) -> None:
    logger.info("AutoDespa: acessando sistema...")
    page.goto(config.AUTODESPA_URL, wait_until="networkidle", timeout=30_000)
    page.wait_for_timeout(2_000)

    if page.locator('#usuario').count() > 0 or page.locator('#senha').count() > 0:
        logger.info("AutoDespa: tela de login detectada.")
        if config.AUTODESPA_EMAIL and config.AUTODESPA_SENHA:
            _fazer_login(page)
        else:
            logger.info("AutoDespa: aguardando login manual (120s)...")
            page.wait_for_selector("#tblReservas", timeout=120_000)
            logger.info("AutoDespa: login manual concluido.")
    else:
        logger.info("AutoDespa: ja autenticado.")


def _fazer_login(page: Page) -> None:
    page.fill('#usuario', config.AUTODESPA_EMAIL)
    page.fill('#senha', config.AUTODESPA_SENHA)
    page.click('#entrar')
    page.wait_for_timeout(3_000)
    try:
        page.wait_for_load_state("networkidle", timeout=15_000)
    except Exception:
        pass
    page.wait_for_timeout(2_000)
    logger.info("AutoDespa: login realizado. URL: {}".format(page.url))


# ---------------------------------------------------------------------------
# Filtrar Entregues
# ---------------------------------------------------------------------------

def filtrar_entregues(page: Page) -> None:
    logger.info("AutoDespa: aplicando filtro 'Entregue'...")

    lista_url = "https://autodespa-prod.deepmindia.com.br/Home/ReservaPlaca"
    if lista_url not in page.url:
        logger.info("AutoDespa: navegando para listagem -> {}".format(lista_url))
        page.goto(lista_url, wait_until="networkidle", timeout=30_000)
        page.wait_for_timeout(2_000)

    # Fecha alerta do sistema se estiver aparecendo
    _fechar_alerta_principal(page)

    # Aguarda a pagina carregar os filtros
    page.wait_for_timeout(1_500)

    # Estrategia 1: checkbox com label "Entregue" (seletor confirmado)
    label_entregue = page.locator("label").filter(has_text="Entregue")
    if label_entregue.count() > 0:
        logger.debug("  Usando filtro por checkbox label 'Entregue'.")
        # Desmarca todos os outros status primeiro (desmarca Entregue se ja marcado)
        label_entregue.first.click()
        page.wait_for_timeout(400)
        # Garante que esta desmarcado
        try:
            label_entregue.first.uncheck()
        except Exception:
            pass
        page.wait_for_timeout(300)
        # Marca apenas Entregue
        label_entregue.first.check()
        page.wait_for_timeout(800)
        logger.debug("  Checkbox 'Entregue' marcado.")
    else:
        # Estrategia 2: select dropdown (metodo anterior)
        logger.debug("  Usando filtro por select#status_despachante.")
        sel_status = page.locator("select#status_despachante")
        if sel_status.count() > 0:
            page.evaluate("""
                () => {
                    const sel = document.getElementById('status_despachante');
                    if (sel) {
                        sel.value = 'Entregue';
                        sel.dispatchEvent(new Event('change', { bubbles: true }));
                    }
                }
            """)
            page.wait_for_timeout(800)

    _clicar_pesquisar(page)
    page.wait_for_selector("#tblReservas tbody tr", timeout=30_000)
    page.wait_for_timeout(1_000)
    logger.info("AutoDespa: filtro aplicado.")


def _clicar_pesquisar(page: Page) -> None:
    seletores = [
        'button:has-text("Pesquisar")',
        'input[value="Pesquisar"]',
        'a:has-text("Pesquisar")',
        '#btnPesquisar',
    ]
    for sel in seletores:
        if page.locator(sel).count() > 0:
            page.click(sel)
            return
    page.keyboard.press("Enter")


def _fechar_alerta_principal(page: Page) -> None:
    """Fecha o modal de alerta do sistema (#alertaPrincipal) se estiver visivel."""
    try:
        # Verifica existencia do alerta (com timeout para nao travar)
        existe = False
        try:
            page.locator("#alertaPrincipal").first.wait_for(state="visible", timeout=3_000)
            existe = True
        except Exception:
            return

        if not existe:
            return

        logger.debug("  Alerta do sistema detectado — fechando...")
        for sel in ["#btAlertaPrincipalFechar", "#btAlertaPrincipalXis", "#alertaPrincipal"]:
            try:
                loc = page.locator(sel)
                loc.first.click(timeout=2_000)
                page.wait_for_timeout(500)
                logger.debug("  Alerta fechado via '{}'.".format(sel))
                return
            except Exception:
                pass
        # Fallback: tecla Escape
        page.keyboard.press("Escape")
        page.wait_for_timeout(500)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Coletar processos da tabela
# ---------------------------------------------------------------------------

def coletar_processos(page: Page, limite: int = 5) -> list:
    logger.info("AutoDespa: coletando ate {} processos...".format(limite))

    processos = page.evaluate("""
        () => {
            const rows = document.querySelectorAll('#tblReservas tbody tr');
            const result = [];
            rows.forEach(row => {
                const cells = row.querySelectorAll('td');
                if (cells.length >= 7) {
                    result.push({
                        id:           (cells[1] ? cells[1].innerText.trim().replace(/^N/, '') : ''),
                        cpf:          cells[2] ? cells[2].innerText.trim() : '',
                        cliente:      cells[3] ? cells[3].innerText.trim() : '',
                        dataInclusao: cells[4] ? cells[4].innerText.trim() : '',
                        vendedor:     cells[5] ? cells[5].innerText.trim() : '',
                        placa:        cells[6] ? cells[6].innerText.trim() : '',
                        status:       cells[7] ? cells[7].innerText.trim() : ''
                    });
                }
            });
            return result;
        }
    """)

    # Filtra por id + placa + garante status Entregue (segunda linha de defesa)
    processos = [
        p for p in processos
        if p.get("id") and p.get("placa")
        and "entregue" in p.get("status", "").lower()
    ][:limite]
    logger.info("AutoDespa: {} processos com status 'Entregue' encontrados.".format(len(processos)))
    return processos


# ---------------------------------------------------------------------------
# Abrir processo individual
# ---------------------------------------------------------------------------

def abrir_processo(page: Page, proc_id: str) -> None:
    url = "{}?{}".format(config.AUTODESPA_URL, proc_id)
    logger.info("AutoDespa: abrindo processo {} -> {}".format(proc_id, url))
    page.goto(url, wait_until="networkidle")
    page.wait_for_timeout(1_500)
    _fechar_alerta_principal(page)


# ---------------------------------------------------------------------------
# Ler placa e IPVA
# ---------------------------------------------------------------------------

def ler_placa_e_ipva(page: Page) -> tuple:
    _clicar_aba(page, "Escolha de Placa")
    page.wait_for_timeout(1_000)

    placa = page.evaluate("""
        () => {
            const checked = document.querySelector('input[name="placasGeradas"]:checked');
            if (!checked) return '';
            const nodes = Array.from(checked.parentElement.childNodes);
            const textos = nodes.map(function(n){ return n.textContent ? n.textContent.trim() : ''; })
                               .filter(function(t){ return t.length > 0; });
            return textos[0] || '';
        }
    """)

    ipva_tipo = page.evaluate("""
        () => {
            const sel = document.getElementById('pagamento_ipva');
            return sel ? sel.value : '';
        }
    """)

    logger.info("  Placa: '{}' | IPVA: '{}'".format(placa, ipva_tipo))
    return placa.strip(), ipva_tipo.strip()


# ---------------------------------------------------------------------------
# Baixar REC.pdf
# ---------------------------------------------------------------------------

def baixar_rec_pdf(page: Page, placa: str) -> Optional[str]:
    _clicar_aba(page, "Documentos Prontos")
    page.wait_for_selector("#tblDocumentosProntos", timeout=15_000)
    page.wait_for_timeout(1_500)

    nome_alvo = "{} REC".format(placa)
    pasta_destino = Path(config.PASTA_PDFS)
    pasta_destino.mkdir(parents=True, exist_ok=True)
    caminho_pdf = str(pasta_destino / "{}_REC.pdf".format(placa))

    if os.path.exists(caminho_pdf):
        logger.info("  REC.pdf ja existe: {}".format(caminho_pdf))
        return caminho_pdf

    existe = page.evaluate("""
        (nomeAlvo) => {
            const alvo = nomeAlvo.toUpperCase();
            const rows = document.querySelectorAll('#tblDocumentosProntos tbody tr');
            for (const row of rows) {
                const txt = (row.innerText || '').toUpperCase();
                if (txt.includes(alvo)) return true;
            }
            return false;
        }
    """, nome_alvo)

    if not existe:
        # Tenta busca mais flexivel: placa + REC em qualquer ordem (case insensitive)
        existe = page.evaluate("""
            (placa) => {
                const rows = document.querySelectorAll('#tblDocumentosProntos tbody tr');
                for (const row of rows) {
                    const txt = (row.innerText || '').toUpperCase();
                    if (txt.includes(placa.toUpperCase()) && txt.includes('REC')) return true;
                }
                return false;
            }
        """, placa)

    if not existe:
        # Loga o conteudo real da tabela para diagnostico
        conteudo = page.evaluate("""
            () => {
                const rows = document.querySelectorAll('#tblDocumentosProntos tbody tr');
                return Array.from(rows).map(r => r.innerText ? r.innerText.trim() : '');
            }
        """)
        logger.warning("  Linha '{}' nao encontrada. Tabela contem: {}".format(nome_alvo, conteudo))
        return None

    # Limpa o src do iframe antes de clicar para detectar quando foi preenchido
    page.evaluate("() => { const f = document.getElementById('iframePdf'); if(f) f.src = ''; }")

    # Clica no botao Ver da linha REC (case insensitive)
    page.evaluate("""
        (params) => {
            const rows = document.querySelectorAll('#tblDocumentosProntos tbody tr');
            for (const row of rows) {
                const txt = (row.innerText || '').toUpperCase();
                const exato = params.exato.toUpperCase();
                const placa = params.placa.toUpperCase();
                if (txt.includes(exato) ||
                    (txt.includes(placa) && txt.includes('REC'))) {
                    const btn = row.querySelector('a, button');
                    if (btn) { btn.click(); return true; }
                }
            }
            return false;
        }
    """, {"exato": nome_alvo, "placa": placa})

    # Aguarda o iframe #iframePdf ter o src preenchido com a URL do PDF
    pdf_url = ""
    for _ in range(15):
        page.wait_for_timeout(500)
        pdf_url = page.evaluate("""
            () => {
                const iframe = document.getElementById('iframePdf');
                const src = iframe ? (iframe.src || iframe.getAttribute('src') || '') : '';
                return (src && src.startsWith('http')) ? src : '';
            }
        """)
        if pdf_url:
            break

    if not pdf_url:
        logger.warning("  iframePdf sem URL apos clique em Ver.")
        _fechar_modal(page)
        return None

    logger.info("  PDF URL: {}".format(pdf_url))
    try:
        response = page.request.get(pdf_url, timeout=30_000)
        ct = response.headers.get("content-type", "")
        if response.ok and "pdf" in ct.lower():
            body = response.body()
            with open(caminho_pdf, "wb") as f:
                f.write(body)
            logger.info("  REC.pdf salvo: {} ({} bytes)".format(caminho_pdf, len(body)))
            _fechar_modal(page)
            return caminho_pdf
        else:
            logger.warning("  Request falhou: status={}, ct={}".format(response.status, ct))
    except Exception as e:
        logger.error("  Falha no download: {}".format(e))

    _fechar_modal(page)
    return None


def _fechar_modal(page: Page) -> None:
    """Fecha o modal #modalVisualizacaoPdf apos visualizacao/download de PDF."""
    try:
        # Tenta botao Fechar
        btn = page.get_by_role("button", name="Fechar")
        if btn.count() > 0:
            btn.first.click(force=True)
            page.wait_for_timeout(500)
            return
        # Fallback: btn-close
        for sel in ['#modalVisualizacaoPdf .btn-close', 'button[aria-label="Close"]', '.btn-close']:
            loc = page.locator(sel)
            if loc.count() > 0:
                loc.first.click(force=True)
                page.wait_for_timeout(500)
                return
        page.keyboard.press("Escape")
        page.wait_for_timeout(500)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Helper: clicar em aba pelo texto
# ---------------------------------------------------------------------------

def _clicar_aba(page: Page, texto: str) -> None:
    seletores = [
        '[role="tab"]:has-text("{}")'.format(texto),
        'a.nav-link:has-text("{}")'.format(texto),
        'li.nav-item:has-text("{}") a'.format(texto),
        'a:has-text("{}")'.format(texto),
    ]
    for sel in seletores:
        loc = page.locator(sel)
        if loc.count() > 0:
            loc.first.click(force=True)
            page.wait_for_timeout(800)
            return
    logger.warning("  Aba '{}' nao encontrada.".format(texto))


# ---------------------------------------------------------------------------
# Extrair datas do processo
# ---------------------------------------------------------------------------

def extrair_datas_processo(page: Page, proc_id: str) -> dict:
    """
    Extrai datas do processo aberto no AutoDespa.
    Retorna dict com: data_inclusao, data_entrega, emissao_nfe
    """
    dados = {
        "data_inclusao": "",
        "data_entrega": "",
        "emissao_nfe": "",
    }

    # Emissao NFe: campo textbox no processo aberto
    try:
        loc = page.get_by_role("textbox", name="Emissão Nfe")
        if loc.count() > 0:
            dados["emissao_nfe"] = loc.first.input_value().strip()
    except Exception:
        pass

    # Data de inclusao e entrega: extrai da tabela #tblReservas
    try:
        dados_tabela = page.evaluate("""
            (procId) => {
                const rows = document.querySelectorAll('#tblReservas tbody tr');
                for (const row of rows) {
                    const cells = row.querySelectorAll('td');
                    if (cells.length < 8) continue;
                    const idCell = (cells[1] ? cells[1].innerText.trim() : '');
                    if (idCell !== procId) continue;
                    const dataInclusao = cells[4] ? cells[4].innerText.trim().split(' ')[0] : '';
                    const statusCell = cells[7] ? cells[7].innerText.trim() : '';
                    let dataEntrega = '';
                    if (statusCell.startsWith('Entregue')) {
                        const lines = statusCell.split(String.fromCharCode(10));
                        if (lines.length >= 2) {
                            dataEntrega = lines[1].split(' ')[0] || '';
                        }
                    }
                    return {inclusao: dataInclusao, entrega: dataEntrega};
                }
                return {inclusao: '', entrega: ''};
            }
        """, proc_id)
        if dados_tabela:
            dados["data_inclusao"] = dados_tabela.get("inclusao", "")
            dados["data_entrega"] = dados_tabela.get("entrega", "")
    except Exception as e:
        logger.debug("  Nao foi possivel extrair datas da tabela: {}".format(e))

    logger.info("  Datas extraidas: inclusao='{}', entrega='{}', nfe='{}'".format(
        dados["data_inclusao"], dados["data_entrega"], dados["emissao_nfe"]))
    return dados
