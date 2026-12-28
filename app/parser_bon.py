"""Parsing bon fiscal: secțiunea RAPORT ZILNIC–TVA, blocuri carburanți, totaluri, data."""

import re

from .config import (
    TIPURI_CARBURANT,
    REGEX_CARBURANTI,
    REGEX_ETICHETE,
    REGEX_DELIMITATORI,
)
from .ocr import (
    normalizeaza_text,
    reconstruieste_linii,
    extrage_numar_din_linie,
    parseaza_data_valida,
    reocr_data_linie,
    ocr_crop_numar,
    gaseste_x_split_coloane,
)
from .preprocesare import deskew_banda, salveaza_debug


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


def reocr_sectiune_doua_coloane(corectata, y_start, y_end, debug_dir=None):
    """
    Fallback țintit: separă secțiunea RAPORT ZILNIC .. RAPORT TVA în stânga/dreapta
    și face re-OCR numeric pe benzile din dreapta, asociindu-le în ordine cu etichetele.
    """
    from .ocr import detecteaza_benzi_valori_dreapta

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
    import pytesseract
    from .config import LIMBA_OCR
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
