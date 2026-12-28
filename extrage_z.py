import os

# Esențial pe procesoare dual-core fără AVX (ex. Intel Pentium G2030):
# limitează thread-urile OpenMP ale Tesseract pentru a evita blocarea CPU (1 sau 2).
OMP_THREAD_LIMIT = "1"
os.environ.setdefault("OMP_THREAD_LIMIT", OMP_THREAD_LIMIT)

import argparse
import datetime
import re
import shutil
import time
import cv2
import numpy as np
import pytesseract
from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

# --- CONFIGURARE GENERALĂ ---
# Pe Windows, decomentează linia de mai jos dacă Tesseract nu este în PATH:
# pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"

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


def normalizeaza_text(text):
    """Convertește textul la majuscule fără diacritice."""
    return text.upper().translate(TABEL_DIACRITICE)


def salveaza_debug(img, folder_img, nume_fisier):
    """Salvează o imagine intermediară în modul de depanare."""
    os.makedirs(folder_img, exist_ok=True)
    cale = os.path.join(folder_img, nume_fisier)
    ok, buf = cv2.imencode(".png", img)
    if ok:
        buf.tofile(cale)


def mascheaza_margini_exterioare(img_gray):
    """Albește doar fundalul foarte închis (ex. masă neagră) de pe marginile extreme ale pozei."""
    h, w = img_gray.shape
    ref = float(np.median(img_gray[:, int(w * 0.3):int(w * 0.7)]))
    prag = ref * 0.38
    rez = img_gray.copy()
    lim_st = int(w * 0.08)
    lim_dr = int(w * 0.92)

    for y0 in range(0, h, 100):
        y1 = min(h, y0 + 100)
        p85 = np.percentile(img_gray[y0:y1, :], 85, axis=0)
        for x in range(lim_st, -1, -1):
            if p85[x] < prag:
                rez[y0:y1, :x + 3] = int(ref)
                break
        for x in range(lim_dr, w):
            if p85[x] < prag:
                rez[y0:y1, x - 3:] = int(ref)
                break
    return rez


def preproceseaza_imagine(cale, debug_dir=None):
    """Încarcă imaginea, corectează iluminarea pe hârtie termică și binarizează adaptiv."""
    date = np.fromfile(cale, dtype=np.uint8)
    img = cv2.imdecode(date, cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise ValueError("Nu pot citi imaginea: " + cale)

    # 1. Redimensionare timpurie la lățimea țintă (menajează RAM și CPU)
    h, w = img.shape
    if w != LATIME_TINTA:
        scara = LATIME_TINTA / float(w)
        nou_h = int(h * scara)
        interp = cv2.INTER_AREA if scara < 1 else cv2.INTER_CUBIC
        img = cv2.resize(img, (LATIME_TINTA, nou_h), interpolation=interp)

    # 2. Eliminare margini exterioare întunecate + estimare iluminare cu MORPH_CLOSE la 25%
    img_curata = mascheaza_margini_exterioare(img)
    mic = cv2.resize(img_curata, (0, 0), fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15))
    fundal_mic = cv2.morphologyEx(mic, cv2.MORPH_CLOSE, kernel)
    fundal_mic = cv2.GaussianBlur(fundal_mic, (0, 0), sigmaX=5)
    fundal = cv2.resize(
        fundal_mic, (img_curata.shape[1], img_curata.shape[0]),
        interpolation=cv2.INTER_LINEAR,
    )
    corectata = cv2.divide(img_curata, np.maximum(fundal, 1), scale=255)

    # 3. Păstrăm o versiune binarizată doar pentru depanare sau fallback punctual
    if debug_dir:
        salveaza_debug(corectata, debug_dir, "01_corectata.png")
        netezit = cv2.GaussianBlur(corectata, (3, 3), 0)
        binara = cv2.adaptiveThreshold(
            netezit, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY, blockSize=31, C=15,
        )
        salveaza_debug(binara, debug_dir, "02_binarizata.png")

    return corectata


def deskew_banda(banda, max_unghi=3.5):
    """Corectează ușoara înclinare a unei benzi folosind varianța proiecției orizontale."""
    h, w = banda.shape
    if h < 30 or w < 120:
        return banda, 0.0

    # Analizăm doar zona centrală (20%..80%) pentru a evita interferența marginilor
    roi = banda[:, int(w * 0.2):int(w * 0.8)]
    mic_w = min(350, roi.shape[1])
    scara = mic_w / float(roi.shape[1])
    mic = cv2.resize(
        roi, (mic_w, max(20, int(roi.shape[0] * scara))),
        interpolation=cv2.INTER_AREA,
    )
    inv = 255 - mic
    _, inv = cv2.threshold(inv, 45, 255, cv2.THRESH_TOZERO)
    mh, mw = inv.shape
    centru = (mw / 2.0, mh / 2.0)

    def scor_unghi(unghi):
        mat = cv2.getRotationMatrix2D(centru, unghi, 1.0)
        rot = cv2.warpAffine(inv, mat, (mw, mh), flags=cv2.INTER_NEAREST)
        return float(np.var(np.sum(rot, axis=1, dtype=np.float64)))

    scor_0 = scor_unghi(0.0)
    cel_mai_bun_unghi, cel_mai_bun_scor = 0.0, scor_0
    for unghi in np.arange(-max_unghi, max_unghi + 0.01, 0.25):
        s = scor_unghi(float(unghi))
        if s > cel_mai_bun_scor:
            cel_mai_bun_scor, cel_mai_bun_unghi = s, float(unghi)

    if cel_mai_bun_scor < scor_0 * 1.03 or abs(cel_mai_bun_unghi) < 0.25:
        return banda, 0.0

    mat = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), cel_mai_bun_unghi, 1.0)
    rotita = cv2.warpAffine(
        banda, mat, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE
    )
    return rotita, cel_mai_bun_unghi


def reconstruieste_linii(img, psm=4, conf_min=0):
    """Rulează OCR și grupează cuvintele pe rânduri după coordonata Y, păstrând box-urile."""
    config_ocr = f"--oem 3 --psm {psm}"
    date = pytesseract.image_to_data(
        img, lang=LIMBA_OCR, config=config_ocr,
        output_type=pytesseract.Output.DICT,
    )

    cuvinte = []
    inaltimi = []
    for i in range(len(date["text"])):
        cuv = date["text"][i].strip()
        try:
            conf = float(date["conf"][i])
        except ValueError:
            conf = -1.0

        if cuv and conf >= conf_min:
            x = date["left"][i]
            y = date["top"][i]
            bw = date["width"][i]
            bh = date["height"][i]
            cy = y + bh / 2.0
            cuvinte.append((cy, x, y, x + bw, y + bh, cuv))
            inaltimi.append(bh)

    if not cuvinte:
        return []

    inaltime_medie = float(np.median(inaltimi))
    toleranta_y = max(8.0, inaltime_medie * 0.55)

    cuvinte.sort(key=lambda item: item[0])
    grupuri = []
    for cy, x1, y1, x2, y2, cuv in cuvinte:
        if not grupuri or abs(cy - grupuri[-1]["cy_med"]) > toleranta_y:
            grupuri.append({
                "cy_med": cy,
                "sum_cy": cy,
                "items": [(x1, y1, x2, y2, cuv)],
            })
        else:
            g = grupuri[-1]
            g["items"].append((x1, y1, x2, y2, cuv))
            g["sum_cy"] += cy
            g["cy_med"] = g["sum_cy"] / len(g["items"])

    linii = []
    for g in grupuri:
        g["items"].sort(key=lambda item: item[0])
        linii.append({
            "cy": g["cy_med"],
            "y1": min(it[1] for it in g["items"]),
            "y2": max(it[3] for it in g["items"]),
            "text": " ".join(it[4] for it in g["items"]),
            "items": g["items"],
        })
    return linii


def parseaza_numar(raw):
    """Convertește un șir numeric OCR în float, tolerând spații și virgulă zecimală."""
    if not raw:
        return None
    curat = raw.replace(" ", "").strip(".,")
    if "," in curat and "." in curat:
        if curat.rfind(",") > curat.rfind("."):
            curat = curat.replace(".", "").replace(",", ".")
        else:
            curat = curat.replace(",", "")
    elif "," in curat:
        curat = curat.replace(",", ".")
    try:
        return float(curat)
    except ValueError:
        return None


def extrage_numar_din_linie(text_linie, zecimale_preferate=None):
    """Extrage ultimul număr valid (2 sau 3 zecimale) de pe o linie OCR, tolerând mici artefacte."""
    curat = text_linie
    # Reparăm confuzii U/O -> 0 în zecimale (inclusiv cu spațiu după punct/virgulă, ex. "900. U0")
    curat = re.sub(r"(\d)\s*[.,]\s*([UO])(\d)\b", r"\g<1>.0\g<3>", curat)
    curat = re.sub(r"(\d)\s*[.,]\s*(\d)[UO]\b", r"\g<1>.\g<2>0", curat)
    # Eliminăm spațiul accidental după separatorul zecimal (ex. "137, 080" -> "137,080", "3 600. 00" -> "3 600.00")
    curat = re.sub(r"([.,])\s+(\d{2,3})\b", r"\1\2", curat)
    # Corectăm artefacte tipice din fața/mijlocul numerelor pe hârtie termică
    curat = re.sub(r"(?:^|\s)[\{\[\(|/](\s*\d{3}[.,]\d{2})", r" 1\1", curat)
    curat = re.sub(r"(\d)\)\s*,\s*(\d{2})\b", r"\1.\2", curat)
    curat = re.sub(r"(\d)-\s+(\d{3}[.,]\d{2})", r"\1 \2", curat)

    regex_num = re.compile(
        r"(?<!\d)(?:\d{1,3}(?:[ .]\d{3})+[.,]\d{2,3}|\d+[.,]\d{2,3})(?!\d|[.,]\d)"
    )
    potriviri = regex_num.findall(curat)
    if not potriviri:
        return None
    if zecimale_preferate in (2, 3):
        for p in reversed(potriviri):
            val_str = p.replace(" ", "").replace(",", ".")
            if "." in val_str and len(val_str.split(".")[-1]) == zecimale_preferate:
                return parseaza_numar(p)
        # Pentru cantitate cerem strict 3 zecimale ca să nu confundăm cu o sumă de bani
        if zecimale_preferate == 3:
            return None
    return parseaza_numar(potriviri[-1])


def detecteaza_tip_si_limite_sectiune(linii):
    """Identifică tipul bonului și indicii/coordonatele Y pentru RAPORT ZILNIC .. RAPORT TVA."""
    norm = [normalizeaza_text(l["text"]) for l in linii]
    text_complet = "\n".join(norm)

    if REGEX_DELIMITATORI["sumar"].search(text_complet):
        return "SUMAR", None, None

    idx_start = None
    idx_end = None
    for i, u in enumerate(norm):
        if idx_start is None:
            if REGEX_DELIMITATORI["raport_zilnic"].search(u):
                idx_start = i
            elif REGEX_DELIMITATORI["tva_antet"].search(u) and "TOTAL" not in u:
                idx_start = max(0, i - 1)
        elif i > idx_start + 2:
            if REGEX_DELIMITATORI["raport_tva"].search(u) and "TOTAL" not in u and "BRUT" not in u:
                idx_end = i
                break
            if REGEX_DELIMITATORI["brut_a"].search(u):
                idx_end = i
                break

    # Fallback dacă titlul RAPORT ZILNIC nu a fost recunoscut, dar există produse petroliere
    if idx_start is None:
        for i, u in enumerate(norm):
            if any(rx.search(u) for rx in REGEX_CARBURANTI.values()) or REGEX_ETICHETE["cantitate"].search(u):
                idx_start = max(0, i - 1)
                break
        if idx_start is not None:
            for i in range(idx_start + 2, len(norm)):
                u = norm[i]
                if REGEX_DELIMITATORI["raport_tva"].search(u) or REGEX_DELIMITATORI["brut_a"].search(u):
                    idx_end = i
                    break

    if idx_start is None or idx_end is None or idx_end <= idx_start + 1:
        return "NECUNOSCUT", None, None

    return "ZILNIC", idx_start, idx_end


def clasifica_linie_stanga(text_norm):
    """Identifică tipul unei linii din secțiunea de carburanți (carburant, câmp sau total)."""
    # Ignorăm linii de zgomot pur sau antetul de cote TVA
    if REGEX_DELIMITATORI["tva_antet"].search(text_norm):
        return ("antet", None)

    if REGEX_DELIMITATORI["total_produse"].search(text_norm):
        return ("total_produse", None)

    for carb, rx in REGEX_CARBURANTI.items():
        if rx.search(text_norm):
            return ("carburant", carb)

    if REGEX_ETICHETE["cantitate"].search(text_norm):
        return ("camp", "cantitate")
    if REGEX_ETICHETE["numerar"].search(text_norm):
        return ("camp", "numerar")
    if REGEX_ETICHETE["card"].search(text_norm):
        return ("camp", "card")

    m_tb = REGEX_ETICHETE["total_bloc"].search(text_norm)
    if m_tb:
        litera = "B" if m_tb.group(1) in ("B", "8") else "A"
        return ("total_bloc", litera)

    # 'TM' doar ca etichetă scurtă (sau prefix pe linie)
    primul_cuv = re.sub(r"[^A-Z0-9]", "", text_norm.split()[0]) if text_norm.split() else ""
    if primul_cuv and REGEX_ETICHETE["tm"].match(primul_cuv):
        return ("camp", "tm")

    return ("necunoscut", None)


def parseaza_linii_sectiune(linii_norm):
    """
    Parsează secțiunea dintre RAPORT ZILNIC și RAPORT TVA în:
    - blocuri per carburant (diesel, benzina, gaz)
    - totaluri generale (pentru validări viitoare, ne-exportate acum în Excel)
    """
    blocuri = {c: {"cantitate": None, "numerar": None, "card": None, "tm": None, "total": None}
               for c in TIPURI_CARBURANT}
    totaluri_generale = {"total": None, "numerar": None, "card": None, "tm": None}

    in_totaluri_generale = False
    carb_curent = None
    # Păstrăm blocuri anonime dacă eticheta carburantului a fost coruptă (ex. Gaz urmat de TOTAL B)
    bloc_anonim = {"cantitate": None, "numerar": None, "card": None, "tm": None, "total": None}

    for linie in linii_norm:
        tip, val = clasifica_linie_stanga(linie)
        if tip == "antet":
            continue

        if tip == "total_produse":
            in_totaluri_generale = True
            carb_curent = None
            totaluri_generale["total"] = extrage_numar_din_linie(linie, zecimale_preferate=2)
            continue

        if in_totaluri_generale:
            if tip == "camp" and val in ("numerar", "card", "tm"):
                totaluri_generale[val] = extrage_numar_din_linie(linie, zecimale_preferate=2)
            continue

        if tip == "carburant":
            carb_curent = val
            bloc_anonim = {"cantitate": None, "numerar": None, "card": None, "tm": None, "total": None}
            # Uneori pe linii înclinate cantitatea apare chiar pe linia carburantului
            num_pe_linie = extrage_numar_din_linie(linie, zecimale_preferate=3)
            if num_pe_linie is not None and blocuri[carb_curent]["cantitate"] is None:
                blocuri[carb_curent]["cantitate"] = num_pe_linie
            continue

        tinta = blocuri[carb_curent] if carb_curent else bloc_anonim
        if tip == "camp":
            zec = 3 if val == "cantitate" else 2
            num = extrage_numar_din_linie(linie, zecimale_preferate=zec)
            if num is not None:
                # Nu suprascriem cantitatea cu un număr cu 2 zecimale dacă avem deja ceva cu 3 zecimale
                if val == "cantitate" and tinta["cantitate"] is not None:
                    continue
                tinta[val] = num
        elif tip == "total_bloc":
            num = extrage_numar_din_linie(linie, zecimale_preferate=2)
            tinta["total"] = num
            # Fallback: TOTAL B (TVA 8%) aparține exclusiv produsului Gaz
            if carb_curent is None and val == "B":
                for k in ("cantitate", "numerar", "card", "tm", "total"):
                    if bloc_anonim[k] is not None and blocuri["gaz"][k] is None:
                        blocuri["gaz"][k] = bloc_anonim[k]
            carb_curent = None
            bloc_anonim = {"cantitate": None, "numerar": None, "card": None, "tm": None, "total": None}

    return blocuri, totaluri_generale


def bloc_are_consistenta(bloc):
    """Verifică dacă un bloc cu date are câmpurile principale valide și ecuația locală consistentă."""
    if bloc["cantitate"] is None and bloc["numerar"] is None and bloc["card"] is None:
        return True  # Carburant absent de pe bon
    if bloc["cantitate"] is None or bloc["total"] is None:
        return False
    suma = (bloc["numerar"] or 0.0) + (bloc["card"] or 0.0) + (bloc["tm"] or 0.0)
    if suma == 0.0 and bloc["total"] > 0.0:
        return False
    return abs(bloc["total"] - suma) <= 0.15


def gaseste_x_split_coloane(banda_cor):
    """Identifică coordonata X a spațiului liber dintre etichetele din stânga și valorile din dreapta."""
    h, w = banda_cor.shape
    y0 = int(h * 0.14)
    roi = banda_cor[y0:, :]
    net = cv2.GaussianBlur(roi, (3, 3), 0)
    bw = cv2.adaptiveThreshold(
        net, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY_INV, blockSize=31, C=13,
    )
    x_min, x_max = int(w * 0.44), int(w * 0.68)
    profil = np.sum(bw[:, x_min:x_max] > 0, axis=0, dtype=np.float64)
    neted = np.convolve(profil, np.ones(15) / 15.0, mode="same")
    return x_min + int(np.argmin(neted))


def detecteaza_benzi_valori_dreapta(banda_cor, x_split):
    """Detectează benzile orizontale din coloana dreaptă care conțin numere."""
    dr = banda_cor[:, max(0, x_split - 12):]
    h, dw = dr.shape
    net = cv2.GaussianBlur(dr, (3, 3), 0)
    bin_dr = cv2.adaptiveThreshold(
        net, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY_INV, blockSize=31, C=13,
    )
    if np.mean(bin_dr[:, -15:]) > 40:
        bin_dr[:, -15:] = 0

    num_lbl, labels, stats, _ = cv2.connectedComponentsWithStats(bin_dr)
    clean_bw = np.zeros_like(bin_dr)
    for lbl in range(1, num_lbl):
        area = stats[lbl, cv2.CC_STAT_AREA]
        cw = stats[lbl, cv2.CC_STAT_WIDTH]
        ch = stats[lbl, cv2.CC_STAT_HEIGHT]
        if area >= 8 and ch <= 80 and not (cw > dw * 0.7 and ch < 25):
            clean_bw[labels == lbl] = 255

    proj_y = np.sum(clean_bw > 0, axis=1)
    benzi = []
    in_b, y0 = False, 0
    for y in range(h):
        if proj_y[y] >= 4 and not in_b:
            in_b, y0 = True, y
        elif proj_y[y] < 4 and in_b:
            in_b = False
            if 12 <= (y - y0) <= 75:
                benzi.append((y0, y))
    if in_b and 12 <= (h - y0) <= 75:
        benzi.append((y0, h))

    rez = []
    for yb1, yb2 in benzi:
        col_sum = np.sum(clean_bw[yb1:yb2, :] > 0, axis=0)
        xs = np.where(col_sum > 0)[0]
        if len(xs) == 0:
            continue
        x1, x2 = int(xs[0]), int(xs[-1]) + 1
        if x2 - x1 < 25:
            continue
        crop = dr[max(0, yb1 - 5):min(h, yb2 + 5), max(0, x1 - 14):min(dw, x2 + 12)]
        rez.append({"cy": (yb1 + yb2) / 2.0, "crop": crop})
    return rez


def ocr_crop_numar(crop, zecimale_dorite=None):
    """Rulează re-OCR dedicat numeric pe un crop de valoare; returnează valoarea și nr. zecimale."""
    up = cv2.resize(crop, (0, 0), fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
    _, c_otsu = cv2.threshold(up, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    c_gray = np.clip((up.astype(np.float32) - 165.0) * 1.3 + 215.0, 0, 255).astype(np.uint8)

    pat = re.compile(r"^\d+\.\d{2,3}$")
    if zecimale_dorite in (2, 3):
        pat = re.compile(rf"^\d+\.\d{{{zecimale_dorite}}}$")

    candidati = []
    # Încercăm întâi Otsu; dacă e valid și rezonabil, mai verificăm gray doar dacă e nevoie
    for idx_m, mat in enumerate((c_otsu, c_gray)):
        pad = cv2.copyMakeBorder(mat, 14, 14, 18, 18, cv2.BORDER_CONSTANT, value=255)
        raw = pytesseract.image_to_string(
            pad, lang=LIMBA_OCR,
            config="--oem 3 --psm 7 -c tessedit_char_whitelist=0123456789.",
        ).strip().replace(" ", "").strip(".")
        if pat.match(raw):
            zec = len(raw.split(".")[-1])
            candidati.append((float(raw), zec))
            # Dacă primul rezultat e valid și are 2/3 zecimale curate, ne oprim după 2 acorduri
            if len(candidati) == 2 and candidati[0] == candidati[1]:
                return candidati[0]

    if not candidati:
        c_adapt = cv2.adaptiveThreshold(
            cv2.GaussianBlur(up, (3, 3), 0), 255,
            cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 35, 13,
        )
        pad = cv2.copyMakeBorder(c_adapt, 14, 14, 18, 18, cv2.BORDER_CONSTANT, value=255)
        raw = pytesseract.image_to_string(
            pad, lang=LIMBA_OCR,
            config="--oem 3 --psm 7 -c tessedit_char_whitelist=0123456789.",
        ).strip().replace(" ", "").strip(".")
        if pat.match(raw):
            return float(raw), len(raw.split(".")[-1])
        return None, 0

    if len(candidati) == 2 and candidati[0][0] != candidati[1][0]:
        # La dezacord, folosim al 3-lea filtru ca tie-breaker
        c_adapt = cv2.adaptiveThreshold(
            cv2.GaussianBlur(up, (3, 3), 0), 255,
            cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 35, 13,
        )
        pad = cv2.copyMakeBorder(c_adapt, 14, 14, 18, 18, cv2.BORDER_CONSTANT, value=255)
        raw = pytesseract.image_to_string(
            pad, lang=LIMBA_OCR,
            config="--oem 3 --psm 7 -c tessedit_char_whitelist=0123456789.",
        ).strip().replace(" ", "").strip(".")
        if pat.match(raw):
            candidati.append((float(raw), len(raw.split(".")[-1])))

    vals = [c[0] for c in candidati]
    u_vals, cnts = np.unique(vals, return_counts=True)
    best_val = float(u_vals[np.argmax(cnts)])
    for v, z in candidati:
        if v == best_val:
            return v, z
    return candidati[0]


def reocr_sectiune_doua_coloane(corectata, y_start, y_end, debug_dir=None):
    """
    Fallback țintit: separă secțiunea RAPORT ZILNIC .. RAPORT TVA în stânga/dreapta
    și face re-OCR numeric pe benzile din dreapta, asociindu-le în ordine cu etichetele.
    """
    h = corectata.shape[0]
    banda = corectata[max(0, y_start - 5):min(h, y_end + 5), :]
    banda_rot, _ = deskew_banda(banda)
    if debug_dir:
        salveaza_debug(banda_rot, debug_dir, "03_sectiune_carburanti.png")

    # Încărcăm pentru cazurile de aliniere cu un rând mai sus (ex. bon înclinat/cutat)
    # Folosim un singur apel --psm 6 pe coloana stângă și unul pe coloana dreaptă (rapid și cu context)
    x_split = gaseste_x_split_coloane(banda_rot)
    x_dr_start = max(0, x_split - 4)
    col_st = banda_rot[:, :x_split + 8]
    col_dr = banda_rot[:, x_dr_start:]
    if debug_dir:
        salveaza_debug(col_st, debug_dir, "03_col_stanga.png")
        salveaza_debug(col_dr, debug_dir, "03_col_dreapta.png")

    linii_st = reconstruieste_linii(col_st, psm=6, conf_min=0)
    linii_dr = reconstruieste_linii(col_dr, psm=6, conf_min=0)

    sloturi = []
    blocuri = {c: {"cantitate": None, "numerar": None, "card": None, "tm": None, "total": None}
               for c in TIPURI_CARBURANT}
    totaluri_generale = {"total": None, "numerar": None, "card": None, "tm": None}

    in_tot_gen = False
    carb_curent = None
    for l in linii_st:
        u = normalizeaza_text(l["text"])
        tip, val = clasifica_linie_stanga(u)
        if tip == "antet":
            continue
        if tip == "total_produse":
            in_tot_gen = True
            carb_curent = None
            sloturi.append((l["cy"], "total_gen", "total"))
            continue
        if in_tot_gen:
            if tip == "camp" and val in ("numerar", "card", "tm"):
                sloturi.append((l["cy"], "total_gen", val))
            continue
        if tip == "carburant":
            carb_curent = val
            continue
        if tip == "camp" and carb_curent:
            sloturi.append((l["cy"], carb_curent, val))
        elif tip == "total_bloc":
            tinta_carb = carb_curent or ("gaz" if val == "B" else None)
            if tinta_carb:
                sloturi.append((l["cy"], tinta_carb, "total"))
            carb_curent = None

    # Extragem valorile numerice din coloana dreaptă (excluzând cotele TVA din antet ex. 8.00%)
    valori_dr = []
    y_min_valori = sloturi[0][0] - 40.0 if sloturi else 0.0
    for l in linii_dr:
        if l["cy"] < y_min_valori:
            continue
        u_dr = normalizeaza_text(l["text"])
        if "%" in u_dr or re.search(r"\b(?:TVA|TUA|TWA|TUR|WAB|TAB|DIESEL|EURO)\b", u_dr):
            continue
        val = extrage_numar_din_linie(l["text"], zecimale_preferate=None)
        x1_item = max(0, min(it[0] for it in l["items"]) - 10)
        x2_item = min(col_dr.shape[1], max(it[2] for it in l["items"]) + 10)
        y1_item = max(0, l["y1"] - 6)
        y2_item = min(col_dr.shape[0], l["y2"] + 6)
        crop_stramt = col_dr[y1_item:y2_item, x1_item:x2_item]

        if val is None and crop_stramt.shape[0] >= 10 and crop_stramt.shape[1] >= 20:
            val, zec = ocr_crop_numar(crop_stramt)
        elif val is not None:
            raw_s = l["text"].replace(" ", "").replace(",", ".")
            m_zec = re.search(r"\.(\d{2,3})\b", raw_s)
            zec = len(m_zec.group(1)) if m_zec else 2
        else:
            zec = 0

        if val is not None:
            valori_dr.append((l["cy"], val, zec, crop_stramt))

    if not sloturi or not valori_dr:
        return blocuri, totaluri_generale

    if len(sloturi) == len(valori_dr):
        perechi = list(zip(sloturi, valori_dr))
    else:
        perechi = []
        folosite = set()
        for sl in sloturi:
            cy_s, tinta, camp = sl
            zec_dorite = 3 if camp == "cantitate" else 2
            best_idx = None
            best_scor = 1e9
            for idx, (cy_v, _, zec_v, _) in enumerate(valori_dr):
                if idx in folosite:
                    continue
                d = abs(cy_v - cy_s)
                if d > 85.0:
                    continue
                penalizare_zec = 0.0 if zec_v == zec_dorite else 60.0
                scor = d + penalizare_zec
                if scor < best_scor:
                    best_scor = scor
                    best_idx = idx
            if best_idx is not None:
                folosite.add(best_idx)
                perechi.append((sl, valori_dr[best_idx]))

    # Re-OCR numeric țintit pe cropurile asociate unui bloc care încă pare inconsistent
    bloc_perechi = {c: [] for c in TIPURI_CARBURANT}
    for sl, vd in perechi:
        _, tinta, camp = sl
        _, valoare, zec, _ = vd
        if camp == "cantitate" and zec != 3:
            continue
        if tinta == "total_gen":
            totaluri_generale[camp] = valoare
        else:
            blocuri[tinta][camp] = valoare
            bloc_perechi[tinta].append((camp, vd))

    for c in TIPURI_CARBURANT:
        b = blocuri[c]
        if not bloc_are_consistenta(b):
            for camp, (_, _, _, crop_s) in bloc_perechi[c]:
                if crop_s.shape[0] >= 10 and crop_s.shape[1] >= 20:
                    zec_d = 3 if camp == "cantitate" else 2
                    v_re, z_re = ocr_crop_numar(crop_s, zecimale_dorite=zec_d)
                    if v_re is not None and z_re == zec_d:
                        b[camp] = v_re

    for c in TIPURI_CARBURANT:
        b = blocuri[c]
        if b["card"] is not None and b["numerar"] and b["total"] is not None:
            if abs(b["card"] - b["total"]) < 0.01 and abs(b["numerar"] - b["total"]) > 0.01:
                b["card"] = None

    return blocuri, totaluri_generale


def combina_blocuri(blocuri_p1, blocuri_p2):
    """Păstrează blocurile consistente din trecerea 1 și completează/repară per câmp din trecerea 2."""
    rezultat = {}
    for carb in TIPURI_CARBURANT:
        b1 = blocuri_p1[carb]
        b2 = blocuri_p2[carb]
        c1 = bloc_are_consistenta(b1) and (b1["cantitate"] is not None)
        c2 = bloc_are_consistenta(b2) and (b2["cantitate"] is not None)

        if c1:
            rezultat[carb] = b1
        elif c2:
            # Preferăm b2, dar păstrăm câmpuri din b1 dacă lipsesc în b2 și nu strică consistența
            rezultat[carb] = b2
        else:
            combinat = {}
            for k in ("cantitate", "numerar", "card", "tm", "total"):
                combinat[k] = b1[k] if b1[k] is not None else b2[k]
            rezultat[carb] = combinat
    return rezultat


def parseaza_data_valida(text):
    """Extrage o dată calendaristică plauzibilă (DD-MM-YYYY) dintr-un text."""
    # Corectăm 'I'/'l' în loc de '1' sau 'O' în loc de '0' în contexte strict de dată
    curat = re.sub(r"(?<=\d)[Il](?=\d|[-./])|(?<=[-./])[Il](?=\d)", "1", text)
    potriviri = re.findall(r"(\d{2})\s*[-./ ]\s*(\d{2})\s*[-./ ]\s*(20\d{2})", curat)
    for zi_s, luna_s, an_s in potriviri:
        zi, luna, an = int(zi_s), int(luna_s), int(an_s)
        if 1 <= zi <= 31 and 1 <= luna <= 12 and 2024 <= an <= 2035:
            return f"{zi:02d}-{luna:02d}-{an}"
    return ""


def reocr_data_linie(corectata, linie):
    """Rulează re-OCR țintit pe zona datei dintr-un rând candidat, decupând strâns token-ul de dată."""
    h, w = corectata.shape
    cy1 = max(0, linie["y1"] - 10)
    cy2 = min(h, linie["y2"] + 10)

    # Căutăm coordonatele X ale token-urilor din dreapta care conțin cifre/separator de dată
    items_dr = [it for it in linie.get("items", []) if it[0] >= w * 0.38]
    date_items = [it for it in items_dr if re.search(r"\d{2}[-./]\d{2}[-./]20\d{2}|20\d{2}", it[4])]
    if date_items:
        cx1 = max(0, min(it[0] for it in date_items) - 18)
        cx2 = min(w, max(it[2] for it in date_items) + 18)
    else:
        cx1 = int(w * 0.44)
        cx2 = w

    crop = corectata[cy1:cy2, cx1:cx2]
    if crop.size == 0:
        return ""

    up = cv2.resize(crop, (0, 0), fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
    _, c_otsu = cv2.threshold(up, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    c_gray = np.clip((up.astype(np.float32) - 165.0) * 1.3 + 215.0, 0, 255).astype(np.uint8)
    c_adapt = cv2.adaptiveThreshold(
        cv2.GaussianBlur(up, (3, 3), 0), 255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 35, 13,
    )
    candidati = []
    for mat in (c_otsu, c_gray, c_adapt):
        pad = cv2.copyMakeBorder(mat, 14, 14, 18, 18, cv2.BORDER_CONSTANT, value=255)
        txt = pytesseract.image_to_string(
            pad, lang=LIMBA_OCR,
            config="--oem 3 --psm 7 -c tessedit_char_whitelist=0123456789-: ",
        ).strip()
        d = parseaza_data_valida(txt)
        if d:
            candidati.append(d)
    if candidati:
        vals, cnts = np.unique(candidati, return_counts=True)
        return str(vals[np.argmax(cnts)])
    return ""


def extrage_data_final(corectata, linii_p1, debug_dir=None):
    """
    Extrage data bonului din al 3-lea rând valid de la finalul bonului,
    folosind rândurile din trecerea 1 (din ultimii 20% ai bonului) și re-OCR țintit la nevoie.
    """
    h = corectata.shape[0]
    if debug_dir:
        salveaza_debug(corectata[int(h * 0.80):, :], debug_dir, "04_zona_data.png")

    linii_jos = [
        l for l in linii_p1
        if l["cy"] >= h * 0.78
        and len(re.sub(r"[^A-Z0-9]", "", normalizeaza_text(l["text"]))) >= 3
    ]

    # Ancorăm după BON FISCAL (al 3-lea rând de la el inclusiv) sau al 3-lea rând valid de la final
    idx_bon = None
    for i in range(len(linii_jos) - 1, max(-1, len(linii_jos) - 4), -1):
        u = normalizeaza_text(linii_jos[i]["text"])
        if REGEX_DELIMITATORI["bon_fiscal"].search(u):
            idx_bon = i
            break

    idx_tinta = (idx_bon - 2) if idx_bon is not None else (len(linii_jos) - 3)
    # Dacă avem FAB.N:, rândul cu data este chiar deasupra lui FAB.N:
    idx_fab = None
    for i in range(len(linii_jos) - 1, max(-1, len(linii_jos) - 5), -1):
        u = normalizeaza_text(linii_jos[i]["text"])
        if REGEX_DELIMITATORI["fab_n"].search(u) and not re.search(r"\d{2}[-./]\d{2}[-./]20\d{2}", u):
            idx_fab = i
            break

    ordine_idx = []
    for idx in [idx_tinta, (idx_fab - 1 if idx_fab is not None else -1), idx_tinta - 1, idx_tinta + 1, idx_tinta - 2]:
        if 0 <= idx < len(linii_jos) and idx not in ordine_idx:
            ordine_idx.append(idx)

    for idx in ordine_idx:
        linie = linii_jos[idx]
        u = normalizeaza_text(linie["text"])
        if REGEX_DELIMITATORI["data_excludere"].search(u):
            continue
        d_p1 = parseaza_data_valida(u)
        if d_p1 and d_p1.endswith("-2026"):
            # Dacă e deja dată completă cu anul 2026 și zi >= 10 sau în accord, verificăm rapid doar dacă ziua începe cu 0
            if not d_p1.startswith("0"):
                return d_p1
        d_re = reocr_data_linie(corectata, linie)
        if d_p1 and d_re and d_p1 != d_re:
            if d_re.endswith("-2026") and not d_p1.endswith("-2026"):
                return d_re
            return d_re
        if d_re:
            return d_re
        if d_p1:
            return d_p1

    # Fallback rapid direct pe ultimii 16% din imaginea grayscale normalizată (--psm 6)
    banda_jos = corectata[int(h * 0.84):, :]
    txt_jos = pytesseract.image_to_string(banda_jos, lang=LIMBA_OCR, config="--oem 3 --psm 6")
    d_str = parseaza_data_valida(normalizeaza_text(txt_jos))
    if d_str:
        return d_str
    for l in reversed(reconstruieste_linii(banda_jos, psm=6, conf_min=0)):
        u = normalizeaza_text(l["text"])
        if REGEX_DELIMITATORI["data_excludere"].search(u):
            continue
        d = parseaza_data_valida(u)
        if d:
            return d
        d_re = reocr_data_linie(banda_jos, l)
        if d_re:
            return d_re

    return ""


def extrage_date_bon(corectata, debug_dir=None):
    """Rulează OCR complet pe imaginea normalizată și extrage carburanții, totalurile și data."""
    linii = reconstruieste_linii(corectata, psm=4, conf_min=0)
    tip, idx_start, idx_end = detecteaza_tip_si_limite_sectiune(linii)

    if tip != "ZILNIC":
        return {"tip": tip, "linii_text": [l["text"] for l in linii]}

    linii_sectiune_norm = [normalizeaza_text(l["text"]) for l in linii[idx_start + 1:idx_end]]
    blocuri_p1, totaluri_p1 = parseaza_linii_sectiune(linii_sectiune_norm)

    # Rulăm re-OCR pe două coloane dacă vreun bloc este inconsistent SAU dacă nu s-a extras niciun carburant
    niciun_carb = all(
        blocuri_p1[c]["cantitate"] is None and blocuri_p1[c]["numerar"] is None and blocuri_p1[c]["card"] is None
        for c in TIPURI_CARBURANT
    )
    necesita_reocr = niciun_carb or any(not bloc_are_consistenta(blocuri_p1[c]) for c in TIPURI_CARBURANT)
    if necesita_reocr or debug_dir:
        y_start = linii[idx_start]["y2"]
        y_end = linii[idx_end]["y1"]
        blocuri_p2, totaluri_p2 = reocr_sectiune_doua_coloane(
            corectata, y_start, y_end, debug_dir=debug_dir
        )
        blocuri = combina_blocuri(blocuri_p1, blocuri_p2)
        totaluri_generale = {
            k: totaluri_p1[k] if totaluri_p1[k] is not None else totaluri_p2[k]
            for k in ("total", "numerar", "card", "tm")
        }
    else:
        blocuri = blocuri_p1
        totaluri_generale = totaluri_p1

    data_bon = extrage_data_final(corectata, linii, debug_dir=debug_dir)

    return {
        "tip": "ZILNIC",
        "data": data_bon,
        "blocuri": blocuri,
        "totaluri_generale": totaluri_generale,
        "linii_text": [l["text"] for l in linii],
    }


def creeaza_backup_excel(fisier):
    """Salvează o copie de siguranță a fișierului Excel existent înainte de rescriere."""
    if not os.path.exists(fisier):
        return None
    baza, ext = os.path.splitext(fisier)
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    cale_backup = f"{baza}.bak_{timestamp}{ext}"
    shutil.copy2(fisier, cale_backup)
    return cale_backup


def scrie_in_excel(randuri, fisier):
    """Scrie un fișier Excel nou cu cele 11 coloane exacte, păstrând backup pentru cel vechi."""
    cale_backup = creeaza_backup_excel(fisier)
    if cale_backup:
        print(f"Copie de siguranță salvată: '{cale_backup}'")

    wb = Workbook()
    ws = wb.active
    ws.title = "Centralizator Z"
    ws.append(COLOANE_EXCEL)
    for cell in ws[1]:
        cell.font = Font(bold=True)

    for r in randuri:
        b = r["blocuri"]
        linie_excel = [
            r["fisier"],
            r["data"] or None,
            b["diesel"]["cantitate"],
            b["diesel"]["numerar"],
            b["diesel"]["card"],
            b["benzina"]["cantitate"],
            b["benzina"]["numerar"],
            b["benzina"]["card"],
            b["gaz"]["cantitate"],
            b["gaz"]["numerar"],
            b["gaz"]["card"],
        ]
        ws.append(linie_excel)

    # Formatare numerică și lățimi lizibile pentru LibreOffice Calc și Excel
    for row_idx in range(2, ws.max_row + 1):
        for col_idx in range(3, 12):
            cell = ws.cell(row=row_idx, column=col_idx)
            if cell.value is not None:
                # Cantitățile (coloanele 3, 6, 9) au 3 zecimale; sumele au 2 zecimale
                cell.number_format = "0.000" if col_idx in (3, 6, 9) else "0.00"

    for col_idx, nume_col in enumerate(COLOANE_EXCEL, start=1):
        litera = get_column_letter(col_idx)
        ws.column_dimensions[litera].width = max(14, len(nume_col) + 3)

    try:
        wb.save(fisier)
    except PermissionError:
        print(f"EROARE: Închide fișierul '{fisier}' din LibreOffice/Excel înainte de a rula scriptul!")
        return False

    print(f"Gata! Am scris {len(randuri)} rânduri în '{fisier}'.")
    return True


def parseaza_argumente():
    parser = argparse.ArgumentParser(
        description="Extragere offline a rapoartelor Z din imagini către Excel (.xlsx)."
    )
    parser.add_argument(
        "--poze", default=FOLDER_POZE,
        help=f"Folderul cu imagini (implicit: {FOLDER_POZE})",
    )
    parser.add_argument(
        "--excel", default=FISIER_EXCEL,
        help=f"Fișierul Excel rezultat (implicit: {FISIER_EXCEL})",
    )
    parser.add_argument(
        "--log", default=FISIER_LOG_TEXT,
        help=f"Fișierul log cu textul OCR (implicit: {FISIER_LOG_TEXT})",
    )
    parser.add_argument(
        "--debug", action="store_true", default=MOD_DEBUG,
        help=f"Salvează imaginile intermediare în '{FOLDER_DEBUG}/'",
    )
    return parser.parse_args()


def main():
    args = parseaza_argumente()
    if not os.path.isdir(args.poze):
        os.makedirs(args.poze)
        print(f"Am creat folderul '{args.poze}'. Pune pozele acolo și rulează din nou.")
        return

    fisiere = sorted(
        f for f in os.listdir(args.poze)
        if f.lower().endswith(EXTENSII_IMAGINI)
    )
    if not fisiere:
        print(f"Nu există imagini în folderul '{args.poze}'.")
        return

    t_start_total = time.perf_counter()
    randuri = []
    ignorate = []

    with open(args.log, "w", encoding="utf-8") as log:
        for nume in fisiere:
            cale = os.path.join(args.poze, nume)
            baza_nume = os.path.splitext(nume)[0]
            debug_dir = os.path.join(FOLDER_DEBUG, baza_nume) if args.debug else None

            print(f"Procesez: {nume} ...")
            t0 = time.perf_counter()
            try:
                corectata = preproceseaza_imagine(cale, debug_dir=debug_dir)
                rez = extrage_date_bon(corectata, debug_dir=debug_dir)
                dt = time.perf_counter() - t0

                log.write(f"=== {nume} ({dt:.2f}s | tip={rez['tip']}) ===\n")
                log.write("\n".join(rez["linii_text"]) + "\n")

                if rez["tip"] != "ZILNIC":
                    msg = f"  -> AVERTISMENT: '{nume}' este tip '{rez['tip']}' (nu RAPORT ZILNIC) — ignorat."
                    print(msg)
                    log.write(msg + "\n\n")
                    ignorate.append(nume)
                    continue

                rez["fisier"] = nume
                randuri.append(rez)
                b = rez["blocuri"]
                rezumat = (
                    f"  -> Data={rez['data'] or '?'} | "
                    f"Diesel=({b['diesel']['cantitate']}, {b['diesel']['numerar']}, {b['diesel']['card']}) | "
                    f"Benz=({b['benzina']['cantitate']}, {b['benzina']['numerar']}, {b['benzina']['card']}) | "
                    f"Gaz=({b['gaz']['cantitate']}, {b['gaz']['numerar']}, {b['gaz']['card']}) "
                    f"[{dt:.2f}s]"
                )
                print(rezumat)
                log.write(rezumat + "\n\n")
            except Exception as exc:
                print(f"  -> EROARE la {nume}: {exc}")
                log.write(f"=== {nume} EROARE: {exc} ===\n\n")

    durata_totala = time.perf_counter() - t_start_total
    print(f"\nProcesare finalizată în {durata_totala:.2f}s ({len(randuri)} rapoarte Z, {len(ignorate)} ignorate).")

    if randuri:
        scrie_in_excel(randuri, args.excel)
    else:
        print("Nu au fost extrase rapoarte Z valide; fișierul Excel nu a fost modificat.")


if __name__ == "__main__":
    main()
