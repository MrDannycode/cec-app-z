# Context tehnic și arhitectură (`cec-app-z`)

Acest fișier rezumă starea curentă a proiectului, deciziile luate și pașii următori planificați, pentru continuitate între sesiuni de lucru.

## 1. Mediu și constrângeri
- **Hardware țintă:** Lenovo IdeaPad 330-15IKB, Intel Core i5-7200U (4 thread-uri, AVX/AVX2/FMA), 20 GB RAM, Ubuntu 26.04.1 LTS.
- **Execuție:** exclusiv pe CPU (fără GPU/CUDA) și **100% offline** la procesarea bonurilor (fără apeluri de rețea sau descărcări).
- **Limba bonurilor și a codului:** bonurile sunt în română fără diacritice; comentariile, mesajele CLI și documentația rămân în limba română.

## 2. Reguli de business neschimbabile
1. **Schema Excel fixă (11 coloane):**
   `fisier`, `data`, `cantitate_diesel`, `numerar_diesel`, `card_diesel`, `cantitate_benzina`, `numerar_benzina`, `card_benzina`, `cantitate_gaz`, `numerar_gaz`, `card_gaz`.
2. **Delimitare strictă a secțiunii:** datele pentru carburanți se extrag **doar între `RAPORT ZILNIC` și `RAPORT TVA`** (pentru a nu amesteca `NUMERAR`/`CARD` din `RAPORT GENERAL`).
3. **Reguli câmpuri și tipuri:**
   - `TM` se recunoaște intern (inclusiv pentru verificarea consistenței locale `total == numerar + card + tm`), dar nu se exportă în Excel.
   - Valorile lipsă rămân `None` (celule goale).
   - Bonurile `RAPORT FISCAL SUMAR` sunt ignorate la scrierea în Excel cu avertisment în consolă și log.
   - La rescrierea `.xlsx`, fișierul existent primește automat backup `.bak_YYYYMMDD_HHMMSS.xlsx`.
4. **Extragerea datei:** din zona de jos a bonului (ancorată pe `BON FISCAL` / `FAB.N:` în ultimii 35% ai bonului, al 3-lea rând valid de la final), validată ca `DD-MM-YYYY` și ignorând linii precum `NR. JE`.

## 3. Arhitectura actuală (branch `feat/rapidocr`)
- **OCR (`app/ocr.py`):**
  - Am înlocuit complet `pytesseract` / Tesseract cu `rapidocr-onnxruntime` (`RapidOCR(use_angle_cls=False, use_cls=False)`), păstrând o instanță singleton pe CPU.
  - `ruleaza_ocr` returnează casetele cu coordonate (`x1, y1, x2, y2, cx, cy, h, text, conf`), iar `reconstruieste_linii` le grupează pe rânduri.
  - `extrage_numar_din_linie` include fallback pentru cantități cu 3 zecimale la care punctul zecimal lipsește (ex. `259 690` → `259.690`).
- **Preprocesare & Multi-bon (`app/preprocesare.py`):**
  - Am eliminat binarizarea adaptivă agresivă și `deskew_banda`; `preproceseaza_matrice` furnizează imagine grayscale curată cu corecție blândă de iluminare (`MORPH_CLOSE` + `cv2.divide`).
  - `extrage_imagini_bonuri` suportă atât poze cu un singur bon, cât și poze cu mai multe bonuri:
    1. `detecteaza_regiuni_bonuri` (OpenCV Otsu + morfologie + `minAreaRect`) separă bonurile distincte pe fundal închis și le decupează/îndreaptă individual.
    2. Dacă OpenCV găsește o singură regiune (ex. mai multe bonuri lipite pe foaie albă), `_grupeaza_coloane_zilnic` detectează antetele `RAPORT ZILNIC` din trecerea RapidOCR și taie fâșii verticale la rezoluția nativă.
    3. Pentru pozele cu un singur bon, casetele deja calculate sunt transmise prin `boxuri_precalculate` către `extrage_date_bon` pentru a evita o a doua rulare OCR.
- **Parser (`app/parser_bon.py`):**
  - `parseaza_sectiune_pe_coloane` separă etichetele din stânga de valorile din dreapta folosind coordonatele X/Y ale casetelor (într-o singură trecere RapidOCR, fără re-OCR pe cropuri).
  - `combina_blocuri` preferă blocurile consistente din parsarea pe coloane și completează din `parseaza_linii_sectiune` la nevoie.
  - `totaluri_generale` este extras și returnat pentru etapa următoare de validare.

## 4. Limitări cunoscute și pași următori
1. **Validarea cu totalurile generale:** implementarea verificării matematice între suma blocurilor per carburant și `totaluri_generale` (`TOTAL VANZARI PRODUSE PETROLIERE`, `NUMERAR`, `CARD`), plus semnalarea cazurilor inconsistente.
2. **Evaluarea pe `ground_truth.csv`:** script/mod de evaluare a acurateței pe un set de referință verificat manual.
3. **Rafinarea segmentării multi-bon (dacă apar erori pe poze reale noi):**
   - În testele curente pe `poze_Z/5881945574754423216.jpg` (4 bonuri lipite pe foaie albă), tăierea verticală simplă poate prinde parțial margini din bonul vecin dacă bonurile sunt înclinate, iar pe `5881945574754423215.jpg` (un bon ținut în mână peste alte bonuri în fundal) poate lipsi câte o valoare (`numerar` la Benzină).
   - Dacă segmentarea OpenCV + coloane `RAPORT ZILNIC` nu face față pe poze cu bonuri lipite/suprapuse sau fundal aglomerat, următorul upgrade recomandat este un detector ușor **YOLOv8n/YOLO11n exportat în `.onnx`** (rulat tot cu `onnxruntime` + OpenCV, ~50–100 bonuri etichetate pentru antrenare).
