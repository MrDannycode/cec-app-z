"""Funcții OCR cu RapidOCR (ONNX Runtime CPU): detecție, grupare linii, parsare numere și dată."""

import re
import cv2
import numpy as np
from rapidocr_onnxruntime import RapidOCR

from .config import TABEL_DIACRITICE
from .preprocesare import salveaza_debug

_MOTOR_OCR = None


def obtine_motor_ocr():
    """Inițializează și păstrează o singură instanță RapidOCR pe CPU (100% offline)."""
    global _MOTOR_OCR
    if _MOTOR_OCR is None:
        _MOTOR_OCR = RapidOCR(use_angle_cls=False, use_cls=False)
    return _MOTOR_OCR


def normalizeaza_text(text):
    """Convertește textul la majuscule fără diacritice."""
    return text.upper().translate(TABEL_DIACRITICE)


def ruleaza_ocr(img, conf_min=0.0, debug_dir=None):
    """Rulează RapidOCR pe imagine și returnează lista de casete cu coordonate și text."""
    motor = obtine_motor_ocr()
    rezultat, _ = motor(img, use_det=True, use_cls=False, use_rec=True)
    if not rezultat:
        return []

    boxuri = []
    for poli, text, scor in rezultat:
        txt = text.strip()
        conf = float(scor)
        if not txt or conf < conf_min:
            continue
        xs = [float(p[0]) for p in poli]
        ys = [float(p[1]) for p in poli]
        x1, x2 = min(xs), max(xs)
        y1, y2 = min(ys), max(ys)
        boxuri.append({
            "x1": x1,
            "y1": y1,
            "x2": x2,
            "y2": y2,
            "cx": (x1 + x2) / 2.0,
            "cy": (y1 + y2) / 2.0,
            "h": y2 - y1,
            "text": txt,
            "conf": conf,
        })

    if debug_dir:
        viz = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR) if img.ndim == 2 else img.copy()
        for b in boxuri:
            cv2.rectangle(
                viz,
                (int(b["x1"]), int(b["y1"])),
                (int(b["x2"]), int(b["y2"])),
                (0, 180, 0),
                2,
            )
        salveaza_debug(viz, debug_dir, "02_ocr_boxuri.png")

    return boxuri


def reconstruieste_linii(boxuri):
    """Grupează casetele RapidOCR pe rânduri după coordonata Y și le sortează pe X."""
    if not boxuri:
        return []

    inaltime_medie = float(np.median([b["h"] for b in boxuri]))
    toleranta_y = max(10.0, inaltime_medie * 0.55)

    sortate = sorted(boxuri, key=lambda b: b["cy"])
    grupuri = []
    for b in sortate:
        if not grupuri or abs(b["cy"] - grupuri[-1]["cy_med"]) > toleranta_y:
            grupuri.append({
                "cy_med": b["cy"],
                "sum_cy": b["cy"],
                "items": [b],
            })
        else:
            g = grupuri[-1]
            g["items"].append(b)
            g["sum_cy"] += b["cy"]
            g["cy_med"] = g["sum_cy"] / len(g["items"])

    linii = []
    for g in grupuri:
        items_x = sorted(g["items"], key=lambda b: b["x1"])
        linii.append({
            "cy": g["cy_med"],
            "y1": min(b["y1"] for b in items_x),
            "y2": max(b["y2"] for b in items_x),
            "text": " ".join(b["text"] for b in items_x),
            "items": items_x,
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
    # Reparăm confuzii U/O -> 0 în zecimale (inclusiv cu spațiu după punct/virgulă)
    curat = re.sub(r"(\d)\s*[.,]\s*([UO])(\d)\b", r"\g<1>.0\g<3>", curat)
    curat = re.sub(r"(\d)\s*[.,]\s*(\d)[UO]\b", r"\g<1>.\g<2>0", curat)
    # Eliminăm spațiul accidental după separatorul zecimal (ex. "102. 350" -> "102.350", "1 900. 00" -> "1 900.00")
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
        # Fallback pentru cantități cu 3 zecimale când punctul zecimal a dispărut (ex. "259 690")
        if zecimale_preferate == 3:
            m_lipsa_punct = re.search(r"(?<!\d)(\d{1,4})\s+(\d{3})(?!\d)", curat)
            if m_lipsa_punct:
                return parseaza_numar(f"{m_lipsa_punct.group(1)}.{m_lipsa_punct.group(2)}")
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


def parseaza_data_valida(text):
    """Extrage o dată calendaristică plauzibilă (DD-MM-YYYY) dintr-un text."""
    curat = re.sub(r"(?<=\d)[Il](?=\d|[-./])|(?<=[-./])[Il](?=\d)", "1", text)
    potriviri = re.findall(r"(\d{2})\s*[-./ ]\s*(\d{2})\s*[-./ ]\s*(20\d{2})", curat)
    for zi_s, luna_s, an_s in potriviri:
        zi, luna, an = int(zi_s), int(luna_s), int(an_s)
        if 1 <= zi <= 31 and 1 <= luna <= 12 and 2024 <= an <= 2035:
            return f"{zi:02d}-{luna:02d}-{an}"
    return ""
