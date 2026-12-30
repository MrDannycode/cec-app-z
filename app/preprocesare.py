"""Preprocesare imagine pentru RapidOCR: încărcare, mascare margini, corecție blândă de iluminare."""

import os
import cv2
import numpy as np

from .config import LATIME_TINTA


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
    """
    Încarcă imaginea și aplică corecție blândă de iluminare pe hârtie termică.
    Returnează imagine grayscale curată (fără binarizare agresivă, optimă pentru RapidOCR).
    """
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

    if debug_dir:
        salveaza_debug(corectata, debug_dir, "01_corectata.png")

    return corectata
