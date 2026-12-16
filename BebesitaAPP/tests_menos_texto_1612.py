"""Menos texto en todo el sitio, sin perder SEO (16-12-2026).

Pedido de Diego: "hay mucho texto... que sea sencillo y entendible y que permita
hacer el flujo esperado, en toda la web, sin afectar al SEO".

Regla aplicada:
- Lo que se hace va en pasos numerados cortos (Arma tu box, Como comprar).
- Lo que explica baja debajo de la herramienta o queda plegado: preguntas
  frecuentes y "Leer mas" de las fichas. El texto plegado sigue en el HTML,
  asi que Google lo lee igual, y el FAQPage del schema sigue describiendo
  preguntas que estan en la pagina.
- No cambia ningun title, description, H1, schema ni URL, y no se pierde
  ningun enlace interno.

Sobre 0f42b9d (origin/main antes del cambio) estas pruebas fallan.
"""
import re

from django.urls import reverse

from .models import PreguntaFrecuente
from .tests_tanda_0311 import _cuerpo, _ld
from .tests_tanda_0312 import _ConPan


def _faq_schema(html):
    return {q["name"]: q["acceptedAnswer"]["text"]
            for n in _ld(html) if n.get("@type") == "FAQPage" for q in n["mainEntity"]}


class ArmaTuBoxEnPasos(_ConPan):

    def test_arriba_van_los_pasos_y_la_lista_parte_despues(self):
        cuerpo = _cuerpo(self._html(reverse("arma_tu_box")))
        antes_del_form = cuerpo.split("data-box-form", 1)[0]
        pasos = re.search(r'<ol class="pasos">(.*?)</ol>', antes_del_form, re.S)
        self.assertIsNotNone(pasos, "los pasos tienen que estar antes de la lista de dulces")
        self.assertEqual(len(re.findall(r"<li>", pasos.group(1))), 3)
        # Los datos que antes iban en la pildora siguen arriba, dentro de los pasos.
        self.assertIn("unidades por producto", pasos.group(1))
        self.assertIn("El empaque del box cuesta $", pasos.group(1))
        # El texto largo ya no esta arriba.
        self.assertNotIn("Se arma con", antes_del_form)
        self.assertNotIn("Sirve para un cumpleaños", antes_del_form)

    def test_el_texto_que_bajo_conserva_palabras_y_enlaces(self):
        cuerpo = _cuerpo(self._html(reverse("arma_tu_box")))
        despues = cuerpo.split("</form>", 1)[1]
        self.assertIn("Sirve para un cumpleaños, un aniversario", despues)
        self.assertIn("Se arma con", despues)
        for producto in (self.barquillos, self.alfajores, self.banados, self.rellenos):
            self.assertIn(f'href="{producto.get_absolute_url()}"', despues)
        self.assertIn('href="/navidad/"', despues)
        self.assertIn('href="/corporativo/"', despues)


class FichasConLeerMas(_ConPan):
    FICHA = "/productos/alfajores/"

    def test_un_parrafo_a_la_vista_y_el_resto_plegado(self):
        html = self._html(self.FICHA)
        sobre = html.split("Sobre este producto", 1)[1].split("También te puede gustar", 1)[0]
        a_la_vista, plegado = sobre.split('<details class="leer-mas">', 1)
        self.assertEqual(len(re.findall(r"<p\b", a_la_vista)), 1)
        self.assertIn("<summary>Leer más</summary>", plegado)
        # Plegado, no borrado: el resto de los parrafos sigue en el HTML.
        self.assertGreaterEqual(len(re.findall(r"<p\b", plegado.split("</details>", 1)[0])), 1)
        self.assertIn('href="/por-mayor/"', sobre)

    def test_las_etiquetas_fijas_ya_no_salen(self):
        html = self._html(self.FICHA)
        for etiqueta in ("Presentación premium", "Elaborado a pedido", "Ideal para regalo"):
            self.assertNotIn(etiqueta, html)

    def test_preguntas_plegadas_y_las_mismas_del_schema(self):
        html = self._html(self.FICHA)
        schema = _faq_schema(html)
        self.assertTrue(schema)
        bloque = html.split("Lo que más nos preguntan", 1)[1].split("<footer", 1)[0]
        plegadas = re.findall(r'<details class="faq-item surface-card nav-faq"([^>]*)>', bloque)
        self.assertEqual(len(plegadas), len(schema))
        self.assertNotIn("open", "".join(plegadas))
        visibles = re.findall(r"<summary><h3>(.*?)</h3></summary>", bloque, re.S)
        self.assertEqual(visibles, list(schema))


class PreguntasPlegadasEnPortadaYPorMayor(_ConPan):

    def setUp(self):
        super().setUp()
        self.faq = PreguntaFrecuente.objects.create(
            pregunta="¿Hacen despacho?", respuesta="Sí, a todo Chile por Paket.", activa=True)

    def test_portada(self):
        cuerpo = _cuerpo(self._html("/"))
        self.assertIn('<details class="faq-item surface-card nav-faq">', cuerpo)
        self.assertIn("<summary><h3>¿Hacen despacho?</h3></summary>", cuerpo)
        self.assertIn("Sí, a todo Chile por Paket.", cuerpo)
        self.assertNotIn('<article class="faq-item', cuerpo)

    def test_por_mayor(self):
        html = self._html(reverse("por_mayor"))
        cuerpo = _cuerpo(html)
        self.assertNotIn('<article class="faq-item', cuerpo)
        for pregunta, respuesta in _faq_schema(html).items():
            self.assertIn(f"<summary><h3>{pregunta}</h3></summary>", cuerpo)


class ComoComprarEnPasos(_ConPan):

    def test_el_catalogo_explica_la_compra_en_pasos(self):
        cuerpo = _cuerpo(self._html(reverse("productos")))
        bloque = cuerpo.split("<h2>Cómo comprar</h2>", 1)[1].split("</section>", 1)[0]
        pasos = re.search(r'<ol class="pasos">(.*?)</ol>', bloque, re.S).group(1)
        self.assertEqual(len(re.findall(r"<li>", pasos)), 4)
        self.assertNotIn('<ul class="check-list', bloque)
        self.assertNotIn("Elige tu favorito", cuerpo)
