"""Configurație generală: căi, constante, coloane Excel și regex-uri configurabile."""

import os
import re

# Esențial pe procesoare dual-core fără AVX (ex. Intel Pentium G2030):
# limitează thread-urile OpenMP ale Tesseract pentru a evita blocarea CPU (1 sau 2).
OMP_THREAD_LIMIT = "1"
os.environ.setdefault("OMP_THREAD_LIMIT", OMP_THREAD_LIMIT)

# Pe Windows, decomentează linia de mai jos dacă Tesseract nu este în PATH:
# pytesseract.pytesseract.tesseract_cmd = r"C:\\Program Files\\Tesseract-OCR\\tesseract.exe"

FOLDER_POZE = "poze_Z"
FISIER_EXCEL = "centralizator_Z.xlsx"
FISIER_LOG_TEXT = "verificare_text_ocr.txt"
FOLDER_DEBUG = "debug_ocr"
LIMBA_OCR = "eng"       # Folosim doar modelul 'eng' (bonurile sunt fără diacritice)
LATIME_TINTA = 1400     # Lățime optimă: cifre lizibile, consum redus de RAM/CPU
MOD_DEBUG = False       # Se poate activa și din linia de comandă cu --debug

EXTENSII_IMAGINI = (".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff")

# Schema fixă a centralizatorului (exact 11 coloane, în această ordine)
COLOANE_EXCEL = [
    "fisier",
    "data",
    "cantitate_diesel",
    "numerar_diesel",
    "card_diesel",
    "cantitate_benzina",
    "numerar_benzina",
    "card_benzina",
    "cantitate_gaz",
    "numerar_gaz",
    "card_gaz",
]

# --- REGULI ȘI ETICHETE CONFIGURABILE (TOLERANTE LA ERORI OCR) ---
TIPURI_CARBURANT = ("diesel", "benzina", "gaz")

REGEX_CARBURANTI = {
    "diesel": re.compile(
        r"(?:EURO\s*)?D[I1]E+S*E*[L!1]|(?:FURO|GYRO|DYRO|TYRO|EYRO)\s*D[I1]E|D[I1]ESEL\s*[59]|P[I1]ESEL\s*[59]",
        re.IGNORECASE,
    ),
    "benzina": re.compile(
        r"BENZ[I1]N[A4]|PREM[I1]UM\s*9[5398]",
        re.IGNORECASE,
    ),
    "gaz": re.compile(
        r"(?:^|[^A-Z0-9])(?:GAZ|CAZ|BAZ|HAZ|FAZ|BAL|FZ|\(AZ)(?:$|[^A-Z0-9])",
        re.IGNORECASE,
    ),
}

REGEX_ETICHETE = {
    "cantitate": re.compile(r"CANT|GANT|RANTS|L[I1]T[HR]|L\s*I\s*T\s*R", re.IGNORECASE),
    "numerar": re.compile(r"NU[MN]ER[A4][RK]|NUHER[A4]R|N[UI]MER|HUAER|MUMER|AUNERRR|HUNERAR", re.IGNORECASE),
    "card": re.compile(r"C[A4]RD|CRD|ORD|CHRD", re.IGNORECASE),
    # 'TM' este recunoscut explicit ca metodă separată și ignorat la exportul Excel
    "tm": re.compile(r"^(?:TM|IM|TI|TH|IH|TF|IF|II|TA|IN|MK|TRI|TL)$", re.IGNORECASE),
    "total_bloc": re.compile(r"(?:TOTAL|TOIAL|TOL|TAL|OTL|TOIL|TORN|TORR)\s*([AB86])", re.IGNORECASE),
}

REGEX_DELIMITATORI = {
    "sumar": re.compile(
        r"FISCAL\s*SUMAR|DE\s*LA\s*RAP\.?\s*Z|VALORI\s*CUMULATE",
        re.IGNORECASE,
    ),
    "raport_zilnic": re.compile(
        r"RAPORT\s*[Z2][I1L]LN|^[I1|\s]*Z[I1L]LN[I1]C",
        re.IGNORECASE,
    ),
    "tva_antet": re.compile(
        r"TVA\s*A\s*[-~]?\s*[29]0",
        re.IGNORECASE,
    ),
    "total_produse": re.compile(
        r"PRODUSE\s*PETROL|TOTAL\s*[UVY]?[A4]NZ[A4]R[I1L]?\s*PROD",
        re.IGNORECASE,
    ),
    "raport_tva": re.compile(
        r"(?:RAPORT|PAPORT|EOPORT|WORT|PORT)\s*T[UVY][AR]|^[^A-Z0-9]*T[UVY][AR][^A-Z0-9]*$",
        re.IGNORECASE,
    ),
    "brut_a": re.compile(r"^[^A-Z0-9]*(?:BRUT|RUT)\s*[A4F]?\b", re.IGNORECASE),
    "bon_fiscal": re.compile(r"BON\s*[FEI1]{1,2}SCAL|[FEI1]SCAL", re.IGNORECASE),
    "fab_n": re.compile(r"FAB\.?\s*N|70100", re.IGNORECASE),
    "data_excludere": re.compile(
        r"NR\.?\s*JE|05-12-2023",
        re.IGNORECASE,
    ),
}

TABEL_DIACRITICE = str.maketrans("ĂÂÎȘȚŞŢ", "AAISTST")
