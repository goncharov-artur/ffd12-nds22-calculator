# ffd12-nds22-calculator

Калькулятор и генератор JSON-спецификаций чеков коррекции по формату ФФД 1.2 на стандартном Python (без сторонних пакетов). Подходит для исправления ставок НДС 22% на ОСН и льготных ставок 5% и 7% на УСН в 2027 году.

Считает старый НДС, новый НДС и точную дельту через Decimal с округлением ROUND_HALF_UP до копеек. По каждому ошибочному чеку собирает пару документов по схеме ФФД 1.2 (сторно ошибочного чека + верный чек коррекции) с тегами 1173, 1174 (1178 + 1179), 1199 и 1192 (ФПД исходного чека). Поддерживает одиночный расчет и пакетную обработку выгрузки CSV из ОФД.

## Установка и запуск

```bash
pip install -e .
ffd12-nds22 calc --amount 48000 --old-rate 20 --new-rate 22 --date 2027-01-12 --fpd 3849102941 --basis-doc "Акт-01/2027" --json
```

### Пакетная обработка CSV

```bash
python -m ffd12_nds22 batch examples/ofd_errors_sample.csv --json-out ffd12_specs.json --csv-out summary.csv
```

## Пример в коде

```python
from ffd12_nds22 import ReceiptCorrectionInput, build_correction_pair

pair = build_correction_pair(
    ReceiptCorrectionInput(
        amount="48000.00",
        old_rate="20%",
        new_rate="22%",
        receipt_date="2027-01-12",
        fpd="3849102941",
        basis_doc="Акт-01/2027",
    )
)
print(pair.old_vat, pair.new_vat, pair.delta_vat)
```

## Теги ФФД 1.2 в JSON-спецификации

| Тег ФФД 1.2 | Назначение | Значения в генераторе |
|---|---|---|
| `1173` | Тип коррекции | `0` (самостоятельно) или `1` (по предписанию ФНС) |
| `1174` | Основание коррекции | Составной реквизит из `1178` и `1179` |
| `1178` | Дата корректируемого расчета | Дата исходного ошибочного чека (`ДД.ММ.ГГГГ`) |
| `1179` | Номер документа основания | Номер акта, служебной записки или требования ИФНС |
| `1192` | Доп. реквизит чека | ФПД исходного ошибочного чека (ставится в оба чека пары) |
| `1199` | Ставка НДС | `6` (без НДС), `5` (0%), `7`/`9` (5%), `8`/`10` (7%), `2`/`4` (10%), `1`/`3` (20%), `11`/`12` (22%) |

## Онлайн-калькулятор и готовая программа для Windows

Проверить один чек в браузере без консоли можно в бесплатном онлайн-калькуляторе: https://gad-production.ru/instrumenty/chek-korrekcii-nds-22/

Для массового исправления сотен и тысяч чеков из ОФД с готовыми заданиями АТОЛ и пояснениями в ИФНС есть программа для Windows "Корректор НДС и СНО" за 14 900 р: https://gad-production.ru/korrektor-nds-sno/

Разбор перехода на НДС 2027 и смежные программы: https://gad-production.ru/nalogi-2027/

По настройке касс, 1С и пакетной коррекции чеков пишите в Telegram @goncharovarturr (https://t.me/goncharovarturr)

---

## English Overview

Zero-dependency Python library and CLI for calculating exact `Decimal` VAT deltas and generating Russian FFD 1.2 correction receipt JSON specs (tags `1173`, `1174`, `1178`, `1179`, `1192`, `1199`) for the 2027 VAT 22% and USN 5%/7% tax rules. Supports single-receipt calculations and batch CSV processing from OFD exports.

- Free online calculator: https://gad-production.ru/instrumenty/chek-korrekcii-nds-22/
- Desktop Windows app (Korrektor NDS & SNO): https://gad-production.ru/korrektor-nds-sno/
- Russian 2027 tax hub: https://gad-production.ru/nalogi-2027/
- Author: Artur Goncharov (`g.a.d.`), Telegram `@goncharovarturr`
- License: MIT
