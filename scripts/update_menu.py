#!/usr/bin/env python3
"""Hastane yemek listesi XLSX -> menu.json dönüştürücü.

Kaynak: Isparta Şehir Hastanesi "Yemek Listesi" sayfasındaki aylık XLSX.
Çıktı : data/menu.json  ->  {"YYYY-MM-DD": {"breakfast": [...], "lunch": [...], "dinner": [...]}}

ÖNEMLİ — sütunlar sabit DEĞİL:
    Sayfanın sütun düzeni değişebiliyor (bir dönem AKŞAM sütunu Q=17 iken kod X=24'ü
    okuyordu ve akşam yemeği hep boş çıkıyordu). Bu yüzden sütunlar başlık satırından
    (TARİH / KAHVALTI / ÖĞLE / AKŞAM) otomatik bulunur. Sütun numarası elle yazılmaz.

Kullanım:
    python3 scripts/update_menu.py                                  # siteden indirir (normal)
    python3 scripts/update_menu.py --xlsx data/yemek_listesi.xlsx   # yerel dosyadan (offline)
    python3 scripts/update_menu.py --selftest                       # ayrıştırıcı öz-testi
"""
from __future__ import annotations

import argparse
import io
import json
import re
import sys
from datetime import datetime
from pathlib import Path

PAGE_URL = 'https://ispartasehir.saglik.gov.tr/TR-471595/yemek-listesi.html'
HEADERS = {'User-Agent': 'Mozilla/5.0 (compatible; hospital-menu-bot/1.0)'}
TURKISH_MONTHS = [
    'ocak', 'subat', 'mart', 'nisan', 'mayis', 'haziran',
    'temmuz', 'agustos', 'eylul', 'ekim', 'kasim', 'aralik',
]

MEAL_SLOTS = ('breakfast', 'lunch', 'dinner')
# Başlık metni -> iç alan adı (Türkçe karakterler sadeleştirildikten sonra karşılaştırılır)
HEADER_TO_SLOT = {
    'KAHVALTI': 'breakfast',
    'OGLE': 'lunch',
    'OGLE YEMEGI': 'lunch',
    'AKSAM': 'dinner',
    'AKSAM YEMEGI': 'dinner',
}
TR_FOLD = str.maketrans({'ı': 'i', 'İ': 'i', 'ş': 's', 'Ş': 'S', 'ğ': 'g', 'Ğ': 'G',
                         'ü': 'u', 'Ü': 'u', 'ö': 'o', 'Ö': 'O', 'ç': 'c', 'Ç': 'C'})
HEADER_SCAN_ROWS = 40          # başlık satırını ilk 40 satırda ara
MAX_BLOCK_GAP = 7              # tarih ile menü satırları arasındaki azami boşluk


def fold(value) -> str:
    """Türkçe karakterleri sadeleştirip başlık karşılaştırmasına hazırlar."""
    if value is None:
        return ''
    return ' '.join(str(value).translate(TR_FOLD).upper().split())


def clean_item(value) -> str:
    """Hücre değerini tek satırlık menü öğesine çevirir; tarih ve boşlukları atar."""
    if value is None or isinstance(value, datetime):
        return ''
    text = ' '.join(str(value).replace('\n', ' ').split())
    # bazı hücrelerde ay adı/tarih tekrarı bulunur, onları menü öğesi sayma
    if not text or re.fullmatch(r'[\d\W]+', text):
        return ''
    return text


def find_layout(ws) -> tuple[int | None, int, dict[str, int], int]:
    """Başlık satırını ve sütun haritasını bulur.

    Döner: (başlık_satırı, tarih_sütunu, {iç_alan: sütun}, bulunan_başlık_satırı_sayısı)
    """
    best = (None, 1, {}, 0)
    for row in range(1, min(ws.max_row, HEADER_SCAN_ROWS) + 1):
        slots: dict[str, int] = {}
        date_col = None
        for col in range(1, ws.max_column + 1):
            head = fold(ws.cell(row, col).value)
            if not head:
                continue
            if head in HEADER_TO_SLOT:
                slots.setdefault(HEADER_TO_SLOT[head], col)
            elif head == 'TARIH':
                date_col = col
        if len(slots) > best[3] or (len(slots) == best[3] and date_col and not best[1]):
            best = (row, date_col or best[1], slots, len(slots))
    header_row, date_col, slots, found = best
    return header_row, date_col, slots, found


def parse_worksheet(ws) -> dict[str, dict[str, list[str]]]:
    """Çalışma sayfasını {tarih: {breakfast, lunch, dinner}} sözlüğüne çevirir."""
    header_row, date_col, slots, found = find_layout(ws)
    if found < 3 or not date_col:
        raise SystemExit(
            f'HATA: başlık satırı bulunamadı (TARİH/KAHVALTI/ÖĞLE/AKŞAM). '
            f'Bulunan sütunlar: {slots or "yok"}. Sayfa düzeni değişmiş olabilir — '
            f'ayrıştırıcıyı ve scripts/test_update_menu.py testini güncelleyin.')

    anchors = [(r, ws.cell(r, date_col).value) for r in range(header_row, ws.max_row + 1)
               if isinstance(ws.cell(r, date_col).value, datetime)]
    if not anchors:
        raise SystemExit('HATA: sayfada hiç tarih hücresi bulunamadı.')

    menu: dict[str, dict[str, list[str]]] = {}
    for i, (row_idx, date) in enumerate(anchors):
        last_row = anchors[i + 1][0] - 1 if i + 1 < len(anchors) else ws.max_row
        last_row = min(last_row, row_idx + MAX_BLOCK_GAP)   # sonraki bloğa taşmayı engelle
        meals: dict[str, list[str]] = {slot: [] for slot in MEAL_SLOTS}

        def add(slot: str, col: int) -> None:
            item = clean_item(ws.cell(r, col).value)
            if item and item not in meals[slot]:
                meals[slot].append(item)

        for r in range(row_idx, last_row + 1):
            for slot, col in slots.items():
                add(slot, col)
            if r != row_idx:
                # Kahvaltı listesi devam satırlarında tarih sütununa taşabiliyor
                # (ör. A9="YAYLA ÇORBA"): o hücreyi kahvaltıya ekle.
                extra = clean_item(ws.cell(r, date_col).value)
                if extra and extra not in meals['breakfast']:
                    meals['breakfast'].append(extra)

        menu[date.strftime('%Y-%m-%d')] = meals

    return dict(sorted(menu.items()))


def validate(menu: dict[str, dict[str, list[str]]]) -> list[str]:
    """Boş kalan bölümleri raporlar; tümüyle boş bir bölüm hatadır (CI'yı düşürür)."""
    warnings: list[str] = []
    days = len(menu)
    for slot in MEAL_SLOTS:
        empty = sum(1 for d in menu.values() if not d[slot])
        if empty == days:
            raise SystemExit(
                f'HATA: "{slot}" bölümü {days} günün tamamında boş çıktı — '
                f'sütun eşlemesi veya kaynak dosya bozuk. (Boş bölüm yayınlanmadı.)')
        if empty:
            warnings.append(f'"{slot}" {empty}/{days} günde boş')
    return warnings


def load_workbook_from_url(url: str = PAGE_URL):
    import requests
    from openpyxl import load_workbook

    print('[1] Sayfa indiriliyor...')
    html = requests.get(url, timeout=30, headers=HEADERS).text
    urls = re.findall(r'https?://[^\s"\'<>]+\.xlsx[^\s"\'<>]*', html)
    print(f'    {len(urls)} XLSX linki bulundu')

    current_month = TURKISH_MONTHS[datetime.now().month - 1]
    best_url = None
    for u in reversed(urls):
        if current_month in u.lower():
            best_url = u
            break
    best_url = best_url or (urls[-1] if urls else None)
    if not best_url:
        raise SystemExit('XLSX linki bulunamadı')
    print(f'    Seçilen: {best_url}')

    print('[2] XLSX indiriliyor...')
    resp = requests.get(best_url, timeout=60, headers=HEADERS)
    print(f'    HTTP {resp.status_code} | {len(resp.content)} bayt | '
          f'{resp.headers.get("Content-Type", "?")}')

    # İndirilen içerik GERÇEKTEN bir XLSX olmalı. Hastane dosya sunucusu boş gövde
    # (Content-Length: 0) veya HTML hata sayfası döndürebiliyor; bu durumda hem
    # commit'lenmiş XLSX yedeğini bozmamak hem de sessizce boş menü yayınlamamak için
    # dosya yazılmadan ÖNCE doğrulanır.
    if len(resp.content) < 1024 or not resp.content.startswith(b'PK\x03\x04'):
        raise SystemExit(
            f'HATA: indirilen içerik geçerli bir XLSX değil '
            f'(HTTP {resp.status_code}, {len(resp.content)} bayt, '
            f'Content-Type: {resp.headers.get("Content-Type", "?")}).\n'
            f'      Kaynak: {best_url}\n'
            f'      data/yemek_listesi.xlsx ve data/menu.json DEĞİŞTİRİLMEDİ.\n'
            f'      Sunucu kaynaklı olabilir (boş gövde / coğrafi erişim kısıtı). '
            f'Elde mevcut XLSX ile üretmek için: python3 scripts/update_menu.py '
            f'--xlsx data/yemek_listesi.xlsx')

    xlsx_path = Path('data/yemek_listesi.xlsx')
    xlsx_path.parent.mkdir(parents=True, exist_ok=True)
    xlsx_path.write_bytes(resp.content)

    return load_workbook(io.BytesIO(resp.content), data_only=True), best_url


def load_workbook_from_file(path: str):
    from openpyxl import load_workbook
    if not Path(path).exists():
        raise SystemExit(f'Dosya yok: {path}')
    return load_workbook(path, data_only=True), f'file://{path}'


def selftest() -> int:
    """Sütun düzeni değişse de AKŞAM verisinin bulunduğunu doğrulayan öz-test."""
    from openpyxl import Workbook

    failures: list[str] = []

    def build(shifts: dict[str, int]) -> dict[str, dict[str, list[str]]]:
        wb = Workbook()
        ws = wb.active
        assert ws is not None
        ws.title = 'TEST'
        cols = {'tarih': 1, 'KAHVALTI': 8 + shifts.get('breakfast', 0),
                'ÖĞLE': 16 + shifts.get('lunch', 0), 'AKŞAM': 17 + shifts.get('dinner', 0)}
        ws.cell(1, cols['tarih'], 'TARİH')
        for key in ('KAHVALTI', 'ÖĞLE', 'AKŞAM'):
            ws.cell(1, cols[key], key)
        ws.cell(2, cols['tarih'], datetime(2026, 12, 1))
        ws.cell(2, cols['KAHVALTI'], 'KAŞAR PEYNİR')
        ws.cell(2, cols['ÖĞLE'], 'MERCİMEK ÇORBA')
        ws.cell(2, cols['AKŞAM'], 'TARHANA ÇORBA')
        ws.cell(3, cols['tarih'], 'YAYLA ÇORBA')          # kahvaltı devamı (A sütunu)
        ws.cell(3, cols['KAHVALTI'], 'TAHİN PEKMEZ')
        ws.cell(3, cols['ÖĞLE'], 'ARNAVUT CİĞERİ(120)')
        ws.cell(3, cols['AKŞAM'], 'KARNIYARIK')
        ws.cell(4, cols['tarih'], datetime(2026, 12, 2))
        ws.cell(4, cols['KAHVALTI'], 'YUMURTA')
        ws.cell(4, cols['ÖĞLE'], 'BALKABAĞI ÇORBA')
        ws.cell(4, cols['AKŞAM'], 'ANADOLU ÇORBA')
        return parse_worksheet(ws)

    # 1) Üretim düzeni (AKŞAM = Q/17)
    m = build({})
    if m['2026-12-01']['dinner'] != ['TARHANA ÇORBA', 'KARNIYARIK']:
        failures.append(f"AKŞAM (Q) okunamadı: {m['2026-12-01']['dinner']}")
    if 'YAYLA ÇORBA' not in m['2026-12-01']['breakfast']:
        failures.append(f"kahvaltı devam sütunu okunamadı: {m['2026-12-01']['breakfast']}")
    if m['2026-12-01']['lunch'] != ['MERCİMEK ÇORBA', 'ARNAVUT CİĞERİ(120)']:
        failures.append(f"ÖĞLE okunamadı: {m['2026-12-01']['lunch']}")
    if len(m) != 2:
        failures.append(f'gün sayısı 2 olmalı: {len(m)}')
    if validate(m):
        failures.append('geçerli menüde uyarı çıktı')

    # 2) Sütunlar kaydırılsa da bulunmalı (eski hatanın geri dönmemesi için)
    m2 = build({'breakfast': 2, 'lunch': 3, 'dinner': 4})
    if m2['2026-12-02']['dinner'] != ['ANADOLU ÇORBA']:
        failures.append(f'kaydırılmış düzende AKŞAM okunamadı: {m2["2026-12-02"]["dinner"]}')

    # 3) Başlık hiç yoksa sessizce boş üretmemeli, hata vermeli
    from openpyxl import Workbook as WB
    ws_empty = WB().active
    ws_empty.cell(1, 1, 'hiçbir şey')
    try:
        parse_worksheet(ws_empty)
        failures.append('başlık yokken hata verilmedi (sessiz boş çıktı riski)')
    except SystemExit:
        pass

    for f in failures:
        print(f'  HATA: {f}')
    print(f'selftest: {"BAŞARISIZ" if failures else "TAMAM"} ({len(failures)} hata)')
    return 1 if failures else 0


def main() -> int:
    ap = argparse.ArgumentParser(description='Yemek listesi XLSX -> menu.json')
    ap.add_argument('--xlsx', help='yerel XLSX dosyası (indirme yapmaz)')
    ap.add_argument('--out', default='data/menu.json')
    ap.add_argument('--selftest', action='store_true', help='ayrıştırıcı öz-testini çalıştır')
    args = ap.parse_args()

    if args.selftest:
        return selftest()

    if args.xlsx:
        wb, source = load_workbook_from_file(args.xlsx)
        print(f'[1] Yerel dosya: {source}')
    else:
        wb, source = load_workbook_from_url()

    ws = wb[wb.sheetnames[0]]
    print(f'[3] Ayrıştırılıyor (sayfa: {ws.title})...')
    header_row, date_col, slots, found = find_layout(ws)
    print(f'    başlık satırı: {header_row} | tarih sütunu: {date_col} | '
          f'bölüm sütunları: {slots}')

    menu = parse_worksheet(ws)
    warnings = validate(menu)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(menu, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

    print(f'[4] {len(menu)} gün yazıldı -> {out}')
    for slot, label in (('breakfast', 'Sabah'), ('lunch', 'Öğle'), ('dinner', 'Akşam')):
        total = sum(len(d[slot]) for d in menu.values())
        print(f'    {label}: {total} öğe')
    for w in warnings:
        print(f'    UYARI: {w}')

    today = datetime.now().strftime('%Y-%m-%d')
    if today in menu:
        print(f'\n[✓] Bugün ({today}):')
        for slot, label in (('breakfast', 'Sabah'), ('lunch', 'Öğle'), ('dinner', 'Akşam')):
            print(f'    {label}: {" • ".join(menu[today][slot]) or "-"}')
    else:
        print(f'[!] {today} menüde yok (kaynak dosya bu ayı içermiyor olabilir)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
