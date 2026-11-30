"""Cada versión fijada en un requirements*.txt aparece igual en su lock con hashes."""
import re
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
PARES = [("requirements.txt", "requirements.lock"),
         ("requirements-dev.txt", "requirements-dev.lock"),
         ("requirements-servicio.txt", "requirements-servicio.lock")]
PIN = re.compile(r"^([A-Za-z0-9_.\-]+)==([^\s;\\]+)")


def nombre(n: str) -> str:
    return re.sub(r"[-_.]+", "-", n.lower())


def fijadas(archivo: str) -> dict[str, str]:
    pines = {}
    for linea in (RAIZ / archivo).read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if linea.startswith("-r "):
            pines.update(fijadas(linea[3:].strip()))
        elif m := PIN.match(linea):
            pines[nombre(m[1])] = m[2]
    return pines


@pytest.mark.parametrize("txt,lock", PARES)
def test_el_lock_trae_las_versiones_del_txt(txt, lock):
    pedidas, bloqueadas = fijadas(txt), fijadas(lock)
    assert pedidas
    distintas = {n: (v, bloqueadas.get(n)) for n, v in pedidas.items() if bloqueadas.get(n) != v}
    assert not distintas, f"{lock} no coincide con {txt}: {distintas}"
