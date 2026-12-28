"""Punct de intrare CLI pentru extragerea rapoartelor Z din imagini către Excel."""

import os
import argparse
import time

from app.config import (
    FOLDER_POZE,
    FISIER_EXCEL,
    FISIER_LOG_TEXT,
    FOLDER_DEBUG,
    EXTENSII_IMAGINI,
    MOD_DEBUG,
)
from app.preprocesare import preproceseaza_imagine
from app.parser_bon import extrage_date_bon
from app.export_excel import scrie_in_excel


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
