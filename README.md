# Extractor Offline Rapoarte Z (`cec-app-z`)

Aplicație Python **100% offline** pentru extragerea datelor din fotografii ale rapoartelor Z (bonuri termice de stație de carburant) și exportul lor într-un centralizator Excel (`.xlsx`).

Proiectată să ruleze pe hardware modest, fără GPU și fără instrucțiuni AVX/AVX2 (ex. **Linux Lite 7.2 x86_64**, **Intel Pentium G2030**, 2 nuclee, 8 GB RAM), folosind exclusiv CPU.

## Structura proiectului

- `extrage_z.py` – scriptul principal (preprocesare OpenCV, OCR Tesseract `eng`, parser modular `RAPORT ZILNIC` – `RAPORT TVA`, extragere dată de la final, export `.xlsx`)
- `requirements.txt` – dependențele Python minimale
- `poze_Z/` – directorul cu imaginile de intrare (`.jpg`, `.png`, `.tif` etc.)
- `centralizator_Z.xlsx` – fișierul Excel rezultat, cu **11 coloane**:
  `fisier`, `data`, `cantitate_diesel`, `numerar_diesel`, `card_diesel`, `cantitate_benzina`, `numerar_benzina`, `card_benzina`, `cantitate_gaz`, `numerar_gaz`, `card_gaz`
- `verificare_text_ocr.txt` – jurnalul textului OCR reconstruit și al rezultatelor pe fiecare imagine
- `debug_ocr/` – (opțional, creat doar cu `--debug`) imaginile intermediare de preprocesare și decupare

## Utilizare

Activare mediu virtual și rulare standard:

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
- Metoda de plată `TM` de pe bon este recunoscută intern dar ignorată la exportul în cele 11 coloane.
- Câmpurile lipsă de pe bon sunt lăsate ca celule goale în Excel.

---

## Transfer și instalare 100% offline pe Linux Lite 7.2 (PC țintă)

Linux Lite 7.2 este bazat pe Ubuntu 24.04 LTS (`noble`, x86_64). Puteți pregăti tot kitul pe laptopul cu internet și apoi să îl instalați pe PC-ul fără internet.

### Pasul 1 — Pe laptop (cu internet): pregătirea kitului offline

1. **Descărcați pachetele Python (`.whl`)** într-un folder `kit_offline/pypi/` (compatibile cu Python 3.12 de pe Linux Lite 7.2):
   ```bash
   mkdir -p kit_offline/pypi
   pip download -r requirements.txt -d kit_offline/pypi \
     --python-version 3.12 --platform manylinux2014_x86_64 --only-binary=:all:
   ```
   *(Notă: dacă pe PC-ul țintă este altă versiune de Python 3, verificați cu `python3 --version` înainte de `pip download` sau folosiți pachetele `.deb` din pasul următor.)*

2. **Alternativ / recomandat pentru CPU fără AVX:** pachetele oficiale Ubuntu/Linux Lite din `apt` (`python3-opencv`, `python3-numpy`, `python3-openpyxl`, `tesseract-ocr`, `tesseract-ocr-eng`) sunt compilate conservator pentru x86_64 fără AVX. Dacă aveți acces la un sistem/container Ubuntu 24.04 sau direct pe PC-ul țintă temporar, puteți salva `.deb`-urile cu `apt-get download`:
   - `tesseract-ocr`
   - `tesseract-ocr-eng`
   - `python3-venv`
   - `python3-pip`
   - și, opțional, `python3-opencv`, `python3-numpy`, `python3-openpyxl`, `python3-pil`

3. **Copiați pe stick USB** întregul folder al proiectului (inclusiv `extrage_z.py`, `requirements.txt`, `README.md`, `kit_offline/` și, dacă doriți, `poze_Z/` — **fără** `.venv/` de pe laptop).

### Pasul 2 — Pe PC-ul țintă (Linux Lite 7.2, offline): instalare

1. Instalați Tesseract (și dependențele `.deb` dacă le-ați descărcat offline):
   ```bash
   cd ~/cec-app-z
   sudo dpkg -i kit_offline/deb/*.deb   # dacă ați adus pachetele .deb
   ```
   *(Sau, dacă instalați o singură dată din rețeaua locală înainte de a deconecta PC-ul: `sudo apt update && sudo apt install -y python3-venv python3-pip tesseract-ocr tesseract-ocr-eng`.)*

2. Creați un mediu virtual curat și instalați librăriile Python offline:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install --no-index --find-links=kit_offline/pypi -r requirements.txt
   ```
   *(Dacă vreun wheel PyPI raportează eroare `Illegal instruction` din cauza lipsei AVX, dezinstalați-l și folosiți pachetele de sistem: `sudo apt install -y python3-opencv python3-numpy python3-openpyxl` + `python3 -m venv --system-site-packages .venv` și instalați offline doar `pytesseract`.)*

### Pasul 3 — Verificare pe PC-ul țintă

```bash
source .venv/bin/activate
tesseract --version
tesseract --list-langs   # trebuie să apară "eng"
python -c "import cv2, numpy, pytesseract, openpyxl; print('OK:', cv2.__version__, numpy.__version__)"
OMP_THREAD_LIMIT=1 python extrage_z.py
```

Deschideți `centralizator_Z.xlsx` în **LibreOffice Calc** și verificați că datele și formatarea numerică sunt afișate corect.
