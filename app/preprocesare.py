"""Preprocesare imagine pentru RapidOCR: segmentare multi-bon, mascare margini, corecție blândă de iluminare."""

import os
import cv2
import numpy as np

from .config import LATIME_TINTA, REGEX_DELIMITATORI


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


def preproceseaza_matrice(img_gray, debug_dir=None):
    """
    Aplică redimensionare și corecție blândă de iluminare pe o imagine grayscale.
    Returnează imagine grayscale curată (fără binarizare agresivă, optimă pentru RapidOCR).
    """
    h, w = img_gray.shape
    if w != LATIME_TINTA:
        scara = LATIME_TINTA / float(w)
        nou_h = max(1, int(h * scara))
        interp = cv2.INTER_AREA if scara < 1 else cv2.INTER_CUBIC
        img_gray = cv2.resize(img_gray, (LATIME_TINTA, nou_h), interpolation=interp)

    img_curata = mascheaza_margini_exterioare(img_gray)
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


def preproceseaza_imagine(cale, debug_dir=None):
    """Încarcă o imagine cu un singur bon și o preprocesează pentru RapidOCR."""
    date = np.fromfile(cale, dtype=np.uint8)
    img = cv2.imdecode(date, cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise ValueError("Nu pot citi imaginea: " + cale)
    return preproceseaza_matrice(img, debug_dir=debug_dir)


def detecteaza_regiuni_bonuri(img_bgr):
    """
    Detectează regiunile bonurilor individuale dintr-o poză folosind prag Otsu și contururi OpenCV.
    Returnează (lista_recturi_minAreaRect, scara_folosita).
    """
    h, w = img_bgr.shape[:2]
    scara = min(1.0, 800.0 / float(max(h, w)))
    mic = cv2.resize(
        img_bgr,
        (max(1, int(w * scara)), max(1, int(h * scara))),
        interpolation=cv2.INTER_AREA,
    )
    gray = cv2.cvtColor(mic, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (7, 7), 0)
    _, mask = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)

    # Închidem micile goluri din interiorul bonului fără a uni bonuri vecine separate
    k_close = cv2.getStructuringElement(cv2.MORPH_RECT, (7, 17))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, k_close)
    k_open = cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, k_open)

    contururi, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    aria_totala = mic.shape[0] * mic.shape[1]
    regiuni = []
    for c in contururi:
        if cv2.contourArea(c) < aria_totala * 0.03:
            continue
        rect = cv2.minAreaRect(c)
        rw, rh = rect[1]
        if min(rw, rh) < 40 or max(rw, rh) < 100:
            continue
        regiuni.append(rect)

    # Sortăm în ordine de citire (rânduri de sus în jos, apoi de la stânga la dreapta)
    regiuni.sort(key=lambda r: (int(r[0][1] // 150), r[0][0]))
    return regiuni, scara


def _decupeaza_bon_din_rect(img_gray, rect, scara, pad_ratio=0.03):
    """Decupează și îndreaptă la verticală un bon din imaginea originală pe baza unui minAreaRect."""
    (cx_m, cy_m), (rw_m, rh_m), unghi = rect
    cx, cy = cx_m / scara, cy_m / scara
    rw, rh = rw_m / scara, rh_m / scara

    # Ne asigurăm că latura lungă a bonului devine verticală (înălțime >= lățime)
    if rw > rh:
        latime, inaltime = rh, rw
        unghi_rot = unghi - 90.0
    else:
        latime, inaltime = rw, rh
        unghi_rot = unghi

    if unghi_rot < -45.0:
        unghi_rot += 90.0
    elif unghi_rot > 45.0:
        unghi_rot -= 90.0

    pad_w = latime * pad_ratio
    pad_h = inaltime * pad_ratio
    crop_w = int(latime + 2 * pad_w)
    crop_h = int(inaltime + 2 * pad_h)

    h_img, w_img = img_gray.shape
    if abs(unghi_rot) < 1.5:
        x1 = max(0, int(cx - crop_w / 2.0))
        y1 = max(0, int(cy - crop_h / 2.0))
        x2 = min(w_img, int(cx + crop_w / 2.0))
        y2 = min(h_img, int(cy + crop_h / 2.0))
        return img_gray[y1:y2, x1:x2]

    mat = cv2.getRotationMatrix2D((cx, cy), unghi_rot, 1.0)
    mat[0, 2] += (crop_w / 2.0) - cx
    mat[1, 2] += (crop_h / 2.0) - cy
    return cv2.warpAffine(
        img_gray, mat, (crop_w, crop_h),
        flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE,
    )


def _grupeaza_coloane_zilnic(boxuri, latime):
    """Găsește centrele X distincte ale antetelor 'RAPORT ZILNIC' din imagine."""
    from .ocr import normalizeaza_text

    ancore = []
    for b in boxuri:
        u = normalizeaza_text(b["text"])
        if REGEX_DELIMITATORI["raport_zilnic"].search(u):
            ancore.append((b["cx"], b["x2"] - b["x1"]))

    if not ancore:
        return []

    ancore.sort(key=lambda item: item[0])
    grupuri = [[ancore[0]]]
    prag_grup = latime * 0.12
    for cx, bw in ancore[1:]:
        if abs(cx - grupuri[-1][-1][0]) <= prag_grup:
            grupuri[-1].append((cx, bw))
        else:
            grupuri.append([(cx, bw)])

    return [
        (sum(x for x, _ in g) / len(g), max(bw for _, bw in g))
        for g in grupuri
    ]


def extrage_imagini_bonuri(cale, debug_dir=None):
    """
    Detectează dacă poza conține unul sau mai multe bonuri (pe masă închisă cu OpenCV
    sau lipite pe foaie albă prin detecția coloanelor 'RAPORT ZILNIC' cu RapidOCR).
    Returnează o listă de tupluri (imagine_corectata, boxuri_precalculate_sau_None).
    """
    from .ocr import ruleaza_ocr

    date = np.fromfile(cale, dtype=np.uint8)
    img_bgr = cv2.imdecode(date, cv2.IMREAD_COLOR)
    if img_bgr is None:
        raise ValueError("Nu pot citi imaginea: " + cale)

    img_gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    regiuni, scara = detecteaza_regiuni_bonuri(img_bgr)

    # Cazul 1: OpenCV a separat clar 2+ bonuri (ex. pe masă închisă la culoare)
    if len(regiuni) >= 2:
        if debug_dir:
            viz = img_bgr.copy()
            for idx, r in enumerate(regiuni, start=1):
                (cx_m, cy_m), (rw_m, rh_m), unghi = r
                rect_mare = ((cx_m / scara, cy_m / scara), (rw_m / scara, rh_m / scara), unghi)
                box = np.int32(cv2.boxPoints(rect_mare))
                cv2.drawContours(viz, [box], 0, (0, 200, 0), 4)
                cv2.putText(
                    viz, f"#{idx}", (int(cx_m / scara), int(cy_m / scara)),
                    cv2.FONT_HERSHEY_SIMPLEX, 2.0, (0, 0, 255), 4,
                )
            salveaza_debug(viz, debug_dir, "00_segmentare_bonuri.png")

        rezultate = []
        for idx, rect in enumerate(regiuni, start=1):
            crop_gray = _decupeaza_bon_din_rect(img_gray, rect, scara)
            if crop_gray.size == 0:
                continue
            sub_debug = os.path.join(debug_dir, f"bon_{idx}") if debug_dir else None
            rezultate.append((preproceseaza_matrice(crop_gray, debug_dir=sub_debug), None))

        if rezultate:
            return rezultate

    # Cazul 2: o singură regiune OpenCV (un bon sau mai multe bonuri lipite pe fundal alb)
    corectata = preproceseaza_matrice(img_gray, debug_dir=debug_dir)
    boxuri = ruleaza_ocr(corectata, conf_min=0.0, debug_dir=debug_dir)
    w_cor = float(corectata.shape[1])
    w_orig = img_gray.shape[1]
    coloane = _grupeaza_coloane_zilnic(boxuri, w_cor)

    # Subcaz 2A: mai multe antete 'RAPORT ZILNIC' alăturate -> tăiem fâșii verticale la rezoluție nativă
    if len(coloane) >= 2:
        praguri_x = [0]
        for i in range(len(coloane) - 1):
            x_mij = ((coloane[i][0] + coloane[i + 1][0]) / 2.0) / w_cor * w_orig
            praguri_x.append(int(x_mij))
        praguri_x.append(w_orig)

        if debug_dir:
            viz = img_bgr.copy()
            for x_split in praguri_x[1:-1]:
                cv2.line(viz, (x_split, 0), (x_split, img_bgr.shape[0]), (0, 0, 255), 4)
            salveaza_debug(viz, debug_dir, "00_segmentare_coloane.png")

        rezultate = []
        for idx in range(len(coloane)):
            x1 = max(0, praguri_x[idx] - int(w_orig * 0.01))
            x2 = min(w_orig, praguri_x[idx + 1] + int(w_orig * 0.01))
            crop_gray = img_gray[:, x1:x2]
            sub_debug = os.path.join(debug_dir, f"bon_{idx + 1}") if debug_dir else None
            rezultate.append((preproceseaza_matrice(crop_gray, debug_dir=sub_debug), None))
        return rezultate

    # Subcaz 2B: un singur 'RAPORT ZILNIC', dar bonul e îngust într-o poză largă cu zgomot lateral
    if len(coloane) == 1:
        cx_c, bw_c = coloane[0]
        if bw_c < w_cor * 0.16:
            cx_orig = (cx_c / w_cor) * w_orig
            jum_lat = (bw_c / w_cor) * w_orig * 1.45
            x1 = max(0, int(cx_orig - jum_lat))
            x2 = min(w_orig, int(cx_orig + jum_lat))
            if (x2 - x1) < w_orig * 0.75:
                crop_gray = img_gray[:, x1:x2]
                return [(preproceseaza_matrice(crop_gray, debug_dir=debug_dir), None)]

    return [(corectata, boxuri)]
