"""Pruebas de las funciones puras que arman el conjunto fuera de distribución (sin red)."""
from construir_ood import del_dominio_con_ruta, es_indice, extraer_locs, muestra

SITEMAP = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://www.ulima.edu.pe/pregrado/ingenieria-de-sistemas</loc></url>
  <url><loc> https://www.ulima.edu.pe/admision?tipo=a&amp;b=1 </loc></url>
  <url><loc><![CDATA[https://www.ulima.edu.pe/biblioteca]]></loc></url>
</urlset>"""


def test_extrae_las_url_de_loc_y_decodifica_entidades():
    assert extraer_locs(SITEMAP) == [
        "https://www.ulima.edu.pe/pregrado/ingenieria-de-sistemas",
        "https://www.ulima.edu.pe/admision?tipo=a&b=1",
        "https://www.ulima.edu.pe/biblioteca",
    ]


def test_reconoce_un_indice_de_sitemaps():
    assert es_indice('<?xml version="1.0"?><sitemapindex xmlns="x"><sitemap><loc>a</loc></sitemap></sitemapindex>')
    assert not es_indice(SITEMAP)


def test_conserva_solo_url_del_dominio_con_ruta():
    assert del_dominio_con_ruta("https://www.ulima.edu.pe/pregrado", "ulima.edu.pe")
    assert del_dominio_con_ruta("https://news.mit.edu/2026/nota", "mit.edu")
    assert not del_dominio_con_ruta("https://www.ulima.edu.pe/", "ulima.edu.pe")       # sin ruta
    assert not del_dominio_con_ruta("https://otro.com/pregrado", "ulima.edu.pe")       # otro dominio
    assert not del_dominio_con_ruta("https://falsoulima.edu.pe/x", "ulima.edu.pe")     # sufijo engañoso
    assert not del_dominio_con_ruta("ftp://www.ulima.edu.pe/x", "ulima.edu.pe")        # otro esquema


def test_muestra_determinista_y_sin_repetidos():
    urls = [f"https://a.com/{i}" for i in range(100)] + ["https://a.com/1"]
    m1, m2 = muestra(urls, 10, semilla=7), muestra(list(reversed(urls)), 10, semilla=7)
    assert m1 == m2
    assert len(m1) == len(set(m1)) == 10


def test_muestra_devuelve_todo_si_hay_pocas():
    assert muestra(["https://a.com/x", "https://a.com/x"], 5, semilla=1) == ["https://a.com/x"]
