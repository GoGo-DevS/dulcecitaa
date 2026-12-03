"""Un producto creado desde el panel sin foto no puede botar su ficha.

03-12-2026: la vista previa de la tanda SEO mostro que partials/producto_detalle.html
usaba p.imagen.url sin revisar si habia foto: si Tamara guarda un producto sin imagen,
su pagina responde 500 en vez de mostrarse.
"""
import shutil
import tempfile

from django.test import override_settings

from .tests_tanda_0311 import _Catalogo, _crear


class FichaSinFoto(_Catalogo):
    def setUp(self):
        self._media = tempfile.mkdtemp(prefix="dulcecita-sinfoto-")
        self._ajuste = override_settings(MEDIA_ROOT=self._media)
        self._ajuste.enable()
        super().setUp()
        self.sin_foto = _crear("Galletas de prueba", 2990, orden=9)
        self.sin_foto.imagen = ""
        self.sin_foto.save()

    def tearDown(self):
        self._ajuste.disable()
        shutil.rmtree(self._media, ignore_errors=True)

    def test_la_ficha_sin_foto_responde_200(self):
        respuesta = self.client.get(f"/productos/{self.sin_foto.slug}/")
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "Galletas de prueba")

    def test_las_fichas_con_foto_siguen_mostrandola(self):
        respuesta = self.client.get(f"/productos/{self.alfajores.slug}/")
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'class="single-detail-image"')

    def test_el_catalogo_con_un_producto_sin_foto_responde_200(self):
        self.assertEqual(self.client.get("/productos/").status_code, 200)
