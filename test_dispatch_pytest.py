import json
import pytest
import models
from models import make_shipment, add_reference, PRODUCTS
from storage import Registry
from search import multi, by_product, by_status, by_destination
from sorting import sort_by_keys, binary_search
from report import summary, export_summary


@pytest.fixture
def reg(tmp_path, monkeypatch):
    # Изолируем файлы JSON во временной папке pytest, чтобы не портить рабочий проект
    monkeypatch.setattr(models, "DICT_PATH", str(tmp_path / "dicts.json"))
    for k, v in (("products", {"АИ-92", "АИ-95", "ДТ", "мазут М-100", "СУГ"}),
                 ("statuses", {"план", "погрузка", "в пути", "доставлено", "отменено"}),
                 ("transports", {"жд", "авто", "вода"})):
        models.DICTS[k].clear()
        models.DICTS[k].update(v)

    r = Registry(str(tmp_path / "shipments.json"))
    demo = [
        ("2026-10-05", "АИ-92", 2400, "НПЗ Омск", "жд", "доставлено"),
        ("2026-11-02", "ДТ", 5100, "Станция Войновка", "жд", "в пути"),
        ("2026-11-18", "АИ-95", 1800, "НПЗ Омск", "авто", "погрузка"),
        ("2026-11-20", "мазут М-100", 7300, "Порт Приморск", "вода", "план"),
        ("2026-11-25", "СУГ", 900, "ГНС Челябинск", "авто", "план"),
    ]
    for date, product, volume, dest, transport, status in demo:
        r.add(make_shipment(r.next_id(), date, product, volume, dest, transport, status))
    return r


def test_01_multi_empty(reg):
    ids = multi(reg)
    assert ids == set()
    assert isinstance(ids, set)


def test_02_multi_one_criterion(reg):
    ids = multi(reg, status="в пути")
    assert ids == by_status(reg, "в пути") == {2}
    assert multi(reg, status="в пути", date_from=None, date_to=None) == ids


def test_03_copy_not_link(reg):
    ids = by_product(reg, "АИ-92")
    ids.add(999)
    assert 999 not in reg.by_product["АИ-92"]
    assert reg.by_product["АИ-92"] == {1}


def test_04_add_reference_twice(reg):
    assert add_reference("products", "Керосин ТС-1") is True
    assert "Керосин ТС-1" in PRODUCTS
    assert add_reference("products", "Керосин ТС-1") is False
    with pytest.raises(KeyError):
        add_reference("no_such", "x")


def test_05_shipment_after_refill(reg):
    add_reference("products", "Керосин ТС-1")
    rec = make_shipment(reg.next_id(), "2026-11-30", "Керосин ТС-1", 1200,
                        "НПЗ Омск", "жд", "план")
    assert rec["product"] == "Керосин ТС-1"
    with pytest.raises(ValueError):
        make_shipment(99, "2026-11-30", "Керосин ТС-2", 100, "НПЗ Омск", "жд", "план")
    reg.add(rec)
    assert 6 in reg.records


def test_06_destination_substring(reg):
    assert by_destination(reg, "Омск") == {1, 3}
    assert by_destination(reg, "Войновка") == {2}
    assert by_destination(reg, "zzz") == set()


def test_07_delete_last_id(reg):
    add_reference("products", "Керосин ТС-1")
    reg.add(make_shipment(reg.next_id(), "2026-11-30", "Керосин ТС-1", 1200,
                          "НПЗ Омск", "жд", "план"))
    assert reg.delete(6) is True
    assert "Керосин ТС-1" not in reg.by_product
    assert by_product(reg, "Керосин ТС-1") == set()
    assert reg.by_product["АИ-92"] == {1}


def test_08_volume_bounds():
    with pytest.raises(ValueError):
        make_shipment(99, "2026-11-30", "АИ-92", 0, "НПЗ Омск", "жд", "план")
    with pytest.raises(ValueError):
        make_shipment(99, "2026-11-30", "АИ-92", 100001, "НПЗ Омск", "жд", "план")


def test_09_summary_and_export(reg, tmp_path):
    add_reference("products", "Керосин ТС-1")
    reg.add(make_shipment(reg.next_id(), "2026-11-30", "Керосин ТС-1", 1200,
                          "НПЗ Омск", "жд", "план"))
    ids = reg.all_ids()
    s = summary(reg, ids)
    assert sum(s["volume_by_product"].values()) == sum(s["volume_by_status"].values()) == 18700
    assert s["unique_destinations"] == 4

    out_file = tmp_path / "summary_test.json"
    assert export_summary(reg, ids, str(out_file)) is True
    assert json.loads(out_file.read_text(encoding="utf-8")) == s

    empty = Registry(str(tmp_path / "empty.json"))
    empty_out = tmp_path / "summary_empty.json"
    assert export_summary(empty, set(), str(empty_out)) is False
    assert not empty_out.exists()


def test_10_persistence(reg):
    r2 = Registry(reg.path)
    assert r2.records == reg.records
    assert r2.by_product["АИ-92"] == {1}


def test_11_edit_remove_ref_and_binary_search(reg):
    assert reg.edit(5, status="погрузка") is True
    assert 5 not in reg.by_status.get("план", set())
    assert 5 in reg.by_status["погрузка"]
    assert reg.records[5]["status"] == "погрузка"

    s = summary(reg, reg.all_ids())
    assert s["volume_by_status"]["погрузка"] == 2700

    ok, reason = reg.remove_reference("statuses", "доставлено")
    assert ok is False and "by_status" in reason

    assert add_reference("products", "Тест-маркер") is True
    ok, reason = reg.remove_reference("products", "Тест-маркер")
    assert ok is True and "Тест-маркер" not in PRODUCTS

    ids_sorted = sort_by_keys(reg, reg.all_ids(), "date")
    assert binary_search(reg, ids_sorted, "date", "2026-11-20") == 4
    assert binary_search(reg, ids_sorted, "date", "2026-12-31") is None
