"""Preprocesare imagine: încărcare, mascare margini, corectare iluminare, deskew."""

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
