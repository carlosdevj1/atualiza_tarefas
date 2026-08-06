import os
from dotenv import load_dotenv

load_dotenv()

AUTODESPA_EMAIL   = os.getenv("AUTODESPA_EMAIL", "")
AUTODESPA_SENHA   = os.getenv("AUTODESPA_SENHA", "")
KAIZEN_EMAIL      = os.getenv("KAIZEN_EMAIL", "")
KAIZEN_SENHA      = os.getenv("KAIZEN_SENHA", "")

MODO_VISIVEL      = os.getenv("MODO_VISIVEL", "false").lower() == "true"
LIMITE_PROCESSOS  = int(os.getenv("LIMITE_PROCESSOS", "5"))
LOG_PASTA         = os.getenv("LOG_PASTA", "./logs")
LOG_CENTRAL_PASTA = os.getenv("LOG_CENTRAL_PASTA", r"C:\automacao\logs")
PASTA_PDFS        = os.getenv("PASTA_PDFS", "./PDFs")

AUTODESPA_URL     = "https://autodespa-prod.deepmindia.com.br/Home/ReservaPlaca"
AUTODESPA_LOGIN   = "https://autodespa-prod.deepmindia.com.br/Account/Login"
KAIZEN_URL        = "https://fidelisencoes.kaizencrm.app.br"
KAIZEN_LOGIN      = "https://fidelisencoes.kaizencrm.app.br/entrar"
