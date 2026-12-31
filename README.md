# Extractor Offline Rapoarte Z (`cec-app-z`)

Aplicație Python **100% offline** pentru extragerea datelor din fotografii ale rapoartelor Z (bonuri termice de stație de carburant — unul sau mai multe bonuri într-o poză) și exportul lor într-un centralizator Excel (`.xlsx`).

Rulează exclusiv pe CPU (100% offline, fără API-uri cloud sau descărcări în timpul procesării), optimizată pentru laptopul țintă: **Lenovo IdeaPad 330-15IKB**, **Intel Core i5-7200U** (4 thread-uri, suport AVX/AVX2/FMA), **20 GB RAM**, **Ubuntu 26.04.1 LTS**.

## Structura proiectului

```
cec-app-z/
├── extrage_z.py          # CLI, bucla pe poze / bonuri detectate și orchestrare
├── requirements.txt      # Dependențe Python (RapidOCR ONNX Runtime pe CPU)
├── README.md
├── CONTEXT.md            # Context tehnic, decizii de arhitectură și pași următori
└── app/
    ├── __init__.py
    ├── config.py         # Căi, constante, COLOANE_EXCEL, regex-uri configurabile
    ├── preprocesare.py   # Segmentare multi-bon, decupare/îndreptare, iluminare
    ├── ocr.py            # Motor RapidOCR (ONNX Runtime CPU), grupare linii, parsing numere/dată
    ├── parser_bon.py     # Secțiunea RAPORT ZILNIC–TVA, parsare pe coloane/linii, totaluri, data
    └── export_excel.py   # Backup .bak_* și scriere .xlsx
```

### Descrierea modulelor

- **`extrage_z.py`** – Punctul de intrare CLI. Parsează argumentele, iterează prin imaginile din folder și prin fiecare bon detectat într-o poză (`<fisier>` pentru un bon, `<fisier>#bon1`, `<fisier>#bon2` etc. pentru poze multi-bon), apelează pipeline-ul și scrie rezultatul în Excel.
- **`app/config.py`** – Constantele și configurările generale: căi implicite, `LATIME_TINTA = 1400`, lista celor 11 coloane `COLOANE_EXCEL`, regex-uri tolerante la erori OCR pentru carburanți, etichete și delimitatori.
- **`app/preprocesare.py`** – Segmentarea multi-bon și preprocesarea OpenCV pentru RapidOCR:
  - detectează bonuri separate pe fundal închis (`detecteaza_regiuni_bonuri` cu prag Otsu + morfologie + `minAreaRect`) sau bonuri alăturate pe fundal alb (prin gruparea antetelor `RAPORT ZILNIC` cu `_grupeaza_coloane_zilnic` și tăiere verticală la rezoluție nativă);
  - aplică redimensionare, mascare margini extreme și corecție blândă de iluminare (`preproceseaza_matrice`), păstrând imagine grayscale curată (fără binarizare adaptivă agresivă).
- **`app/ocr.py`** – Interfața cu `rapidocr-onnxruntime` (`RapidOCR(use_angle_cls=False, use_cls=False)` cu modelele ONNX incluse local), reconstrucția rândurilor după coordonatele Y/X (`reconstruieste_linii`), extragerea numerelor (`extrage_numar_din_linie`) și validarea datei (`parseaza_data_valida`).
- **`app/parser_bon.py`** – Logica de business: identificarea tipului bonului (`ZILNIC` / `SUMAR` / `NECUNOSCUT`), delimitarea secțiunii `RAPORT ZILNIC` – `RAPORT TVA`, parsarea pe coloane stânga/dreapta din coordonatele casetelor (`parseaza_sectiune_pe_coloane`) combinată cu parsarea pe linii (`parseaza_linii_sectiune`), calculul `totaluri_generale` și extragerea datei din zona de jos (`extrage_data_final`).
- **`app/export_excel.py`** – Crearea backup-ului `.bak_YYYYMMDD_HHMMSS.xlsx` și scrierea fișierului `.xlsx` cu formatare numerică și lățimi de coloane.

## Instalare și rulare

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Modelele ONNX ale `rapidocr-onnxruntime` (`ch_PP-OCRv3_det_infer.onnx`, `ch_PP-OCRv3_rec_infer.onnx`, `ch_ppocr_mobile_v2.0_cls_infer.onnx`) sunt incluse local în pachet, deci după instalare aplicația rulează **100% offline**.

Rulare standard:

```bash
source .venv/bin/activate
python extrage_z.py
```

Opțiuni disponibile din linia de comandă:

```bash
# Salvează imaginile intermediare în debug_ocr/ pentru depanare
python extrage_z.py --debug

# Specificați căi personalizate
python extrage_z.py --poze poze_Z --excel centralizator_Z.xlsx --log verificare_text_ocr.txt
```

Note importante de funcționare:
- Dacă `centralizator_Z.xlsx` există deja, scriptul salvează automat o copie de siguranță (`centralizator_Z.bak_YYYYMMDD_HHMMSS.xlsx`) înainte de a scrie fișierul nou.
- Bonurile care nu sunt `RAPORT ZILNIC` (ex. `RAPORT FISCAL SUMAR`) sunt ignorate la scrierea în Excel, cu avertisment în consolă și în `verificare_text_ocr.txt`.
- Metoda de plată `TM` de pe bon este recunoscută intern, dar ignorată la exportul în cele 11 coloane.
- Câmpurile lipsă de pe bon rămân celule goale (`None`) în Excel.

## Fișiere de date

- `poze_Z/` – directorul cu imaginile de intrare (`.jpg`, `.jpeg`, `.png`, `.bmp`, `.tif`, `.tiff`)
- `centralizator_Z.xlsx` – fișierul Excel rezultat, cu **11 coloane**:
  `fisier`, `data`, `cantitate_diesel`, `numerar_diesel`, `card_diesel`, `cantitate_benzina`, `numerar_benzina`, `card_benzina`, `cantitate_gaz`, `numerar_gaz`, `card_gaz`
- `verificare_text_ocr.txt` – jurnalul textului OCR reconstruit și al rezultatelor pe fiecare bon
- `debug_ocr/` – (opțional, creat doar cu `--debug`) imaginile intermediare (`00_segmentare_bonuri.png` / `00_segmentare_coloane.png`, `01_corectata.png`, `02_ocr_boxuri.png`, `03_zona_data.png`)
