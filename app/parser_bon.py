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
    ruleaza_ocr,
    reconstruieste_linii,
    extrage_numar_din_linie,
    parseaza_data_valida,
)
from .preprocesare import salveaza_debug


def detecteaza_tip_si_limite_sectiune(linii):
    """Identifică tipul bonului și indicii pentru secțiunea RAPORT ZILNIC .. RAPORT TVA."""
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

    primul_cuv = re.sub(r"[^A-Z0-9]", "", text_norm.split()[0]) if text_norm.split() else ""
    if primul_cuv and REGEX_ETICHETE["tm"].match(primul_cuv):
        return ("camp", "tm")

    return ("necunoscut", None)


def _bloc_gol():
    return {"cantitate": None, "numerar": None, "card": None, "tm": None, "total": None}


def parseaza_linii_sectiune(linii_norm):
    """Parsează secțiunea linie cu linie (când eticheta și valoarea sunt aliniate pe Y)."""
    blocuri = {c: _bloc_gol() for c in TIPURI_CARBURANT}
    totaluri_generale = {"total": None, "numerar": None, "card": None, "tm": None}

    in_totaluri_generale = False
    carb_curent = None
    bloc_anonim = _bloc_gol()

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
            bloc_anonim = _bloc_gol()
            # Eliminăm numele carburantului (ex. "Euro Diesel 5") ca să nu se lipească "5" de cantitate
            linie_fara_carb = REGEX_CARBURANTI[val].sub(" ", linie)
            linie_fara_carb = re.sub(r"^\s*[59]5?\b", " ", linie_fara_carb.strip())
            num_pe_linie = extrage_numar_din_linie(linie_fara_carb, zecimale_preferate=3)
            if num_pe_linie is not None and blocuri[carb_curent]["cantitate"] is None:
                blocuri[carb_curent]["cantitate"] = num_pe_linie
            continue

        tinta = blocuri[carb_curent] if carb_curent else bloc_anonim
        if tip == "camp":
            zec = 3 if val == "cantitate" else 2
            num = extrage_numar_din_linie(linie, zecimale_preferate=zec)
            if num is not None:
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
            bloc_anonim = _bloc_gol()

    return blocuri, totaluri_generale


def parseaza_sectiune_pe_coloane(boxuri_sectiune, latime_img):
    """
    Separă casetele RapidOCR din secțiune în coloana stângă (etichete) și coloana dreaptă (valori)
    folosind coordonatele X/Y. Gestionează robust bonurile ușor înclinate sau cutate.
    """
    blocuri = {c: _bloc_gol() for c in TIPURI_CARBURANT}
    totaluri_generale = {"total": None, "numerar": None, "card": None, "tm": None}

    prag_x = latime_img * 0.62
    boxuri_st = [b for b in boxuri_sectiune if b["cx"] < prag_x]
    boxuri_dr = sorted([b for b in boxuri_sectiune if b["cx"] >= prag_x], key=lambda b: b["cy"])

    linii_st = reconstruieste_linii(boxuri_st)
    sloturi = []
    in_tot_gen = False
    carb_curent = None
    y_primul_carburant = None

    for l in linii_st:
        u = normalizeaza_text(l["text"])
        tip, val = clasifica_linie_stanga(u)
        if tip == "antet":
            continue
        if tip == "total_produse":
            in_tot_gen = True
            carb_curent = None
            num_inline = extrage_numar_din_linie(u, zecimale_preferate=2)
            if num_inline is not None:
                totaluri_generale["total"] = num_inline
            else:
                sloturi.append((l["cy"], "total_gen", "total"))
            continue
        if in_tot_gen:
            if tip == "camp" and val in ("numerar", "card", "tm"):
                sloturi.append((l["cy"], "total_gen", val))
            continue
        if tip == "carburant":
            carb_curent = val
            if y_primul_carburant is None:
                y_primul_carburant = l["cy"]
            continue
        if tip == "camp":
            # Dacă eticheta Gaz a fost coruptă, rămâne slot anonim până la TOTAL B
            tinta = carb_curent or "anonim"
            sloturi.append((l["cy"], tinta, val))
        elif tip == "total_bloc":
            tinta_carb = carb_curent or ("gaz" if val == "B" else None)
            if tinta_carb:
                # Asociem eventualele sloturi anonime precedente acestui carburant
                sloturi = [
                    (cy_s, tinta_carb if t_s == "anonim" else t_s, c_s)
                    for cy_s, t_s, c_s in sloturi
                ]
                sloturi.append((l["cy"], tinta_carb, "total"))
            carb_curent = None

    # Extragem valorile numerice din coloana dreaptă (inclusiv cele aliniate cu numele carburantului)
    valori_dr = []
    if y_primul_carburant is not None:
        y_min_valori = y_primul_carburant - 50.0
    elif sloturi:
        y_min_valori = sloturi[0][0] - 180.0
    else:
        y_min_valori = 0.0
    for b in boxuri_dr:
        if b["cy"] < y_min_valori:
            continue
        u_dr = normalizeaza_text(b["text"])
        if "%" in u_dr or re.search(r"\b(?:TVA|TUA|TWA|TUR|WAB|TAB|DIESEL|EURO)\b", u_dr):
            continue

        # Verificăm mai întâi cu 2 sau 3 zecimale explicite, apoi fallback pentru cantitate fără punct
        val = extrage_numar_din_linie(b["text"], zecimale_preferate=None)
        zec = 0
        if val is not None:
            raw_s = re.sub(r"([.,])\s+(\d{2,3})\b", r"\1\2", b["text"]).replace(" ", "").replace(",", ".")
            m_zec = re.search(r"\.(\d{2,3})\b", raw_s)
            zec = len(m_zec.group(1)) if m_zec else 2
        else:
            val_cant = extrage_numar_din_linie(b["text"], zecimale_preferate=3)
            if val_cant is not None:
                val, zec = val_cant, 3

        if val is not None:
            valori_dr.append((b["cy"], val, zec))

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
            for idx, (cy_v, _, zec_v) in enumerate(valori_dr):
                if idx in folosite:
                    continue
                d = abs(cy_v - cy_s)
                if d > 110.0:
                    continue
                penalizare_zec = 0.0 if zec_v == zec_dorite else 60.0
                scor = d + penalizare_zec
                if scor < best_scor:
                    best_scor = scor
                    best_idx = idx
            if best_idx is not None:
                folosite.add(best_idx)
                perechi.append((sl, valori_dr[best_idx]))

    for (_, tinta, camp), (_, valoare, zec) in perechi:
        if tinta == "anonim":
            continue
        if camp == "cantitate" and zec != 3:
            continue
        if tinta == "total_gen":
            totaluri_generale[camp] = valoare
        else:
            blocuri[tinta][camp] = valoare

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


def combina_blocuri(blocuri_col, blocuri_linii):
    """Preferă parsarea pe coloane (robustă la înclinare) și completează din liniile clasice la nevoie."""
    rezultat = {}
    for carb in TIPURI_CARBURANT:
        bc = blocuri_col[carb]
        bl = blocuri_linii[carb]
        cc = bloc_are_consistenta(bc) and (bc["cantitate"] is not None)
        cl = bloc_are_consistenta(bl) and (bl["cantitate"] is not None)

        if cc:
            rezultat[carb] = bc
        elif cl:
            rezultat[carb] = bl
        else:
            rezultat[carb] = {
                k: bc[k] if bc[k] is not None else bl[k]
                for k in ("cantitate", "numerar", "card", "tm", "total")
            }
    return rezultat


def extrage_data_final(corectata, linii, debug_dir=None):
    """
    Extrage data bonului din al 3-lea rând valid de la finalul bonului
    (din ultimii 35% ai bonului, ancorat pe BON FISCAL / FAB.N), ignorând linii precum NR. JE.
    """
    h = corectata.shape[0]
    if debug_dir:
        salveaza_debug(corectata[int(h * 0.65):, :], debug_dir, "03_zona_data.png")

    linii_jos = [
        l for l in linii
        if l["cy"] >= h * 0.65
        and len(re.sub(r"[^A-Z0-9]", "", normalizeaza_text(l["text"]))) >= 3
    ]

    idx_bon = None
    for i in range(len(linii_jos) - 1, max(-1, len(linii_jos) - 4), -1):
        u = normalizeaza_text(linii_jos[i]["text"])
        if REGEX_DELIMITATORI["bon_fiscal"].search(u):
            idx_bon = i
            break

    idx_tinta = (idx_bon - 2) if idx_bon is not None else (len(linii_jos) - 3)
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
        u = normalizeaza_text(linii_jos[idx]["text"])
        if REGEX_DELIMITATORI["data_excludere"].search(u):
            continue
        d = parseaza_data_valida(u)
        if d:
            return d

    # Fallback: căutăm în ordine inversă în toate rândurile din zona de jos
    for l in reversed(linii_jos):
        u = normalizeaza_text(l["text"])
        if REGEX_DELIMITATORI["data_excludere"].search(u):
            continue
        d = parseaza_data_valida(u)
        if d:
            return d

    return ""


def extrage_date_bon(corectata, debug_dir=None, boxuri_precalculate=None):
    """Rulează RapidOCR o singură dată pe imagine și extrage carburanții, totalurile și data."""
    boxuri = (
        boxuri_precalculate
        if boxuri_precalculate is not None
        else ruleaza_ocr(corectata, conf_min=0.0, debug_dir=debug_dir)
    )
    linii = reconstruieste_linii(boxuri)
    tip, idx_start, idx_end = detecteaza_tip_si_limite_sectiune(linii)

    if tip != "ZILNIC":
        return {"tip": tip, "linii_text": [l["text"] for l in linii]}

    y_start = linii[idx_start]["y2"]
    y_end = linii[idx_end]["y1"]
    boxuri_sectiune = [b for b in boxuri if y_start - 10.0 <= b["cy"] <= y_end + 10.0]

    blocuri_col, totaluri_col = parseaza_sectiune_pe_coloane(boxuri_sectiune, corectata.shape[1])
    linii_sectiune_norm = [normalizeaza_text(l["text"]) for l in linii[idx_start + 1:idx_end]]
    blocuri_linii, totaluri_linii = parseaza_linii_sectiune(linii_sectiune_norm)

    blocuri = combina_blocuri(blocuri_col, blocuri_linii)
    totaluri_generale = {
        k: totaluri_col[k] if totaluri_col[k] is not None else totaluri_linii[k]
        for k in ("total", "numerar", "card", "tm")
    }
    data_bon = extrage_data_final(corectata, linii, debug_dir=debug_dir)

    return {
        "tip": "ZILNIC",
        "data": data_bon,
        "blocuri": blocuri,
        "totaluri_generale": totaluri_generale,
        "linii_text": [l["text"] for l in linii],
    }
