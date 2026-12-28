"""Funcții OCR: apeluri Tesseract, grupare linii, re-OCR numeric și pentru dată."""

import re
import cv2
import numpy as np
import pytesseract

from .config import LIMBA_OCR, REGEX_DELIMITATORI, TABEL_DIACRITICE
from .preprocesare import deskew_banda, salveaza_debug


def normalizeaza_text(text):
    """Convertește textul la majuscule fără diacritice."""
    return text.upper().translate(TABEL_DIACRITICE)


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
