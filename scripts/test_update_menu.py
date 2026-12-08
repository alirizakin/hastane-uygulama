#!/usr/bin/env python3
"""scripts/update_menu.py için regresyon testleri.

Neden var: sayfanın sütun düzeni değiştiğinde (AKŞAM sütunu Q=17 iken kod X=24'ü
okuyordu) akşam yemeği sessizce boş yayınlanmıştı — uygulama "Akşam: veri yok"
gösteriyordu. Bu testler hem mevcut düzeni hem de kaydırılmış düzenleri doğrular
ve boş bölüm sessizce yayınlanmasın diye doğrulayıcıyı sınar.

Çalıştırma: python3 scripts/test_update_menu.py   (CI: workflow içinde çağrılır)
"""
import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from openpyxl import Workbook

import update_menu as um


def make_sheet(shifts=None, with_headers=True):
    """Gerçek dosyanın düzenini taklit eden küçük bir çalışma sayfası üretir."""
    shifts = shifts or {}
    ws = Workbook().active
    assert ws is not None
    cols = {
        'tarih': 1,
        'KAHVALTI': 8 + shifts.get('breakfast', 0),
        'ÖĞLE': 16 + shifts.get('lunch', 0),
        'AKŞAM': 17 + shifts.get('dinner', 0),
    }
    if with_headers:
        ws.cell(1, cols['tarih'], 'TARİH')
        for key in ('KAHVALTI', 'ÖĞLE', 'AKŞAM'):
            ws.cell(1, cols[key], key)
    ws.cell(2, cols['tarih'], datetime(2026, 12, 1))
    ws.cell(2, cols['KAHVALTI'], 'KAŞAR PEYNİR')
    ws.cell(2, cols['ÖĞLE'], 'MERCİMEK ÇORBA')
    ws.cell(2, cols['AKŞAM'], 'TARHANA ÇORBA')
    ws.cell(3, cols['tarih'], 'YAYLA ÇORBA')          # kahvaltı devamı (tarih sütunu)
    ws.cell(3, cols['KAHVALTI'], 'TAHİN PEKMEZ')
    ws.cell(3, cols['ÖĞLE'], 'ARNAVUT CİĞERİ(120)')
    ws.cell(3, cols['AKŞAM'], 'KARNIYARIK')
    ws.cell(4, cols['tarih'], datetime(2026, 12, 2))
    ws.cell(4, cols['KAHVALTI'], 'YUMURTA')
    ws.cell(4, cols['ÖĞLE'], 'BALKABAĞI ÇORBA')
    ws.cell(4, cols['AKŞAM'], 'ANADOLU ÇORBA')
    return ws, cols


class LayoutTests(unittest.TestCase):
    def test_production_layout_reads_all_three_meals(self):
        """Üretim düzeni: AKŞAM = Q (17). Eski hata: X (24) okunuyordu -> boş."""
        menu = um.parse_worksheet(make_sheet()[0])
        self.assertEqual(['TARHANA ÇORBA', 'KARNIYARIK'], menu['2026-12-01']['dinner'])
        self.assertEqual(['MERCİMEK ÇORBA', 'ARNAVUT CİĞERİ(120)'], menu['2026-12-01']['lunch'])
        self.assertEqual(['KAŞAR PEYNİR', 'TAHİN PEKMEZ', 'YAYLA ÇORBA'],
                         menu['2026-12-01']['breakfast'])
        self.assertEqual(2, len(menu))

    def test_columns_are_detected_not_hardcoded(self):
        """Sütunlar kaydırılsa bile başlıktan bulunmalı."""
        menu = um.parse_worksheet(make_sheet({'breakfast': 2, 'lunch': 3, 'dinner': 4})[0])
        self.assertEqual(['ANADOLU ÇORBA'], menu['2026-12-02']['dinner'])
        self.assertEqual(['YUMURTA'], menu['2026-12-02']['breakfast'])

    def test_missing_headers_fail_loudly(self):
        """Başlık yoksa sessizce boş menü üretmemeli."""
        with self.assertRaises(SystemExit):
            um.parse_worksheet(make_sheet(with_headers=False)[0])

    def test_turkish_headers_without_diacritics(self):
        """Türkçe karakterler sadeleştirilerek karşılaştırılır."""
        self.assertEqual('OGLE', um.fold('ÖĞLE'))
        self.assertEqual('AKSAM', um.fold('akşam'))
        self.assertEqual('KAHVALTI', um.fold(' Kahvaltı '))


class ValidationTests(unittest.TestCase):
    def test_fully_empty_meal_section_is_an_error(self):
        menu = {'2026-12-01': {'breakfast': ['A'], 'lunch': ['B'], 'dinner': []},
                '2026-12-02': {'breakfast': ['A'], 'lunch': ['B'], 'dinner': []}}
        with self.assertRaises(SystemExit):
            um.validate(menu)

    def test_partially_empty_meal_section_warns_only(self):
        menu = {'2026-12-01': {'breakfast': ['A'], 'lunch': ['B'], 'dinner': ['C']},
                '2026-12-02': {'breakfast': ['A'], 'lunch': ['B'], 'dinner': []}}
        self.assertEqual(['"dinner" 1/2 günde boş'], um.validate(menu))

    def test_clean_item_drops_dates_and_noise(self):
        self.assertEqual('', um.clean_item(datetime(2026, 12, 1)))
        self.assertEqual('', um.clean_item('  '))
        self.assertEqual('KAŞAR PEYNİR', um.clean_item('  KAŞAR\n PEYNİR '))


if __name__ == '__main__':
    unittest.main(verbosity=2)
