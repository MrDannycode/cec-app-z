"""Export Excel: backup .bak și scriere .xlsx cu formatare."""

import os
import shutil
import datetime
from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from .config import COLOANE_EXCEL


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
