import datetime as dt

from scraper import bandeja, consolidar
from scraper import personas as P
from scraper.modelo import Aviso


def av(titulo="Analista de Marketing", empresa="Acme", ubicacion="San Isidro, Buenos Aires", modalidad="presencial",
       descripcion="Tareas de marketing.", salario=None, portal="bumeran", url=None, fecha="2026-12-15T10:00:00"):
    return Aviso(portal=portal, portal_id="1", titulo=titulo, empresa=empresa, ubicacion=ubicacion, modalidad=modalidad,
                 salario=salario, fecha_publicacion=fecha, url=url or f"https://x.com/{portal}/{titulo}/{empresa}",
                 descripcion=descripcion)


YO = P.cargar("yo")


def test_perfil_yo_y_plantilla():
    assert YO.activo and YO.roles and YO.acepta_sabados is True
    assert [z.nombre for z in YO.zonas][:2] == ["Zona norte", "CABA"]
    assert "venta" not in YO.descartar_si_dice and "community manager" in YO.descartar_si_dice
    assert YO.piso_sueldo_secret == "PISO_SUELDO"           # el valor nunca está en el repo
    assert [p.id for p in P.activas()] == ["yo"]           # la plantilla nunca cuenta


def test_zonas_en_orden():
    assert YO.zona(av(ubicacion="Vicente López, Buenos Aires"))[0] == "Zona norte"
    assert YO.zona(av(ubicacion="Pilar, Buenos Aires"))[0] == "Zona norte"
    assert YO.zona(av(ubicacion="Capital Federal, Buenos Aires"))[0] == "CABA"
    assert YO.zona(av(ubicacion="Morón, Buenos Aires"))[0] == "Resto de AMBA"
    assert YO.zona(av(ubicacion="Argentina", modalidad="remoto"))[0] == "Remoto"
    assert YO.zona(av(ubicacion="Córdoba"))[0] == P.OTRA_ZONA
    norte, caba, amba = (YO.zona(av(ubicacion=u))[1] for u in ("Tigre", "Palermo, CABA", "Quilmes"))
    assert norte < caba < amba


def test_descarta_por_frases_del_perfil():
    m = lambda d, t="Analista de Marketing": YO.motivo_descarte(av(titulo=t, descripcion=d), "CABA", False, None)
    assert m("Vas a prospectar clientes nuevos.") == "dice «prospectar»"
    assert m("Generar oportunidades comerciales con pymes.") == "dice «generar oportunidades comerciales»"
    assert m("Buscamos vendedor/a para el local.") == "dice «vendedor»"
    assert m("Puesto: Ejecutiva de Ventas.") == "dice «ejecutiva de ventas»"
    assert m("Rol de asesor/a comercial.") == "dice «asesor/a comercial»"
    assert m("Cumplimiento de objetivos de venta mensuales.") == "dice «cumplimiento de objetivos de venta»"
    # "venta" sola ya no descarta
    assert m("Materiales para medios y punto de venta.") is None
    assert m("Crecimiento de leads y de venta ecommerce.") is None
    assert m("Apoyo en la venta de servicios.") is None
    assert m("Tareas.", t="Community Manager Jr") == "dice «community manager»"
    assert m("Te sentís cómodo para aparecer en cámara.") == "dice «aparecer en camara»"
    assert m("Grabar vlogs semanales.") == "dice «vlogs»"
    assert m("Reportes al área de ventas.") is None          # "venta" no descarta "ventas"
    assert m("Planificación de contenidos y campañas.") is None


def test_sabados_y_otros_filtros():
    assert P.pide_sabados(av(descripcion="Horario de lunes a sábados de 9 a 13."))
    assert P.pide_sabados(av(descripcion="Disponibilidad fines de semana."))
    assert not P.pide_sabados(av(descripcion="Lunes a viernes, sin fines de semana."))
    assert not P.pide_sabados(av(descripcion="Horario de oficina."))
    otra = P.desde_dict("x", {"activo": True, "roles": ["a"], "acepta_sabados": False, "modalidad": ["remoto"]})
    assert otra.motivo_descarte(av(modalidad="remoto"), "CABA", True, None) == "pide sábados"
    assert otra.motivo_descarte(av(modalidad="presencial"), "CABA", False, None) == "modalidad presencial"


def test_piso_de_sueldo_desde_secret(monkeypatch):
    monkeypatch.delenv("PISO_SUELDO", raising=False)
    m = lambda s: YO.motivo_descarte(av(salario=s), "CABA", False, s)
    assert YO.piso_neto is None and m("$900.000 neto") is None             # sin secret: no se filtra
    monkeypatch.setenv("PISO_SUELDO", "1000000")
    assert YO.piso_neto == 1000000 and P.umbral_bruto(1000000) == 1204000
    assert m("$900.000 neto") == "sueldo debajo del piso"
    assert m("$900.000 en mano") == "sueldo debajo del piso"
    assert m("$1.050.000 neto") is None
    assert m("$1.150.000 bruto") == "sueldo debajo del piso"              # bruto: contra 1.204.000
    assert m("$1.150.000") == "sueldo debajo del piso"                    # no aclara = bruto
    assert m("$1.210.000 bruto") is None
    assert m("$1.000.000 - $1.500.000 bruto") is None                     # rango: cuenta el más alto
    assert m(None) is None                                                # sin sueldo: entra
    assert m("USD 900") is None                                           # dólares: no se filtra


def test_roles_secundarios_entran_con_menos_prioridad():
    assert {"deportes", "prensa", "eventos", "producción audiovisual", "producción de contenidos", "medios"} <= set(YO.roles)
    assert YO.titulo_relevante("Coordinador de Eventos") and YO.titulo_relevante("Periodista deportivo")
    assert YO.area("Analista de Marketing Digital") == 0 and YO.area("Productor de Eventos") == 1
    archivos = [(None, {"avisos": [av(titulo="Productor de Eventos", ubicacion="Tigre").to_dict(),
                                   av(titulo="Analista de Contenidos", ubicacion="Quilmes", empresa="B").to_dict()]})]
    ofertas, _ = consolidar.preparar(YO, archivos, vistos={})
    assert [o["aviso"].titulo for o in ofertas] == ["Analista de Contenidos", "Productor de Eventos"]
    assert all(o["estado"] == P.NUEVA for o in ofertas)                   # no se descartan


def test_sueldo_nunca_se_inventa():
    assert P.sueldo(av()) is None
    assert P.sueldo(av(salario="$1.300.000 bruto mensual")) == "$1.300.000 bruto mensual"
    assert P.sueldo(av(descripcion="Sueldo: $ 950.000 netos.")).startswith("$ 950.000")
    o = {"aviso": av(), "zona": "Zona norte", "sueldo": None, "sabados": False, "estado": P.NUEVA}
    assert consolidar.fila(o, dt.date(2026, 12, 16))[5] == P.SIN_SUELDO


def test_duplicados_por_empresa_y_puesto_no_por_link():
    assert bandeja.clave("Acmé  S.A.", "Analista de  Marketing") == bandeja.clave("acme s.a.", "analista de marketing")
    archivos = [(None, {"avisos": [av(portal="bumeran", url="https://b/1").to_dict()]}),
                (None, {"avisos": [av(titulo="ANALISTA DE MARKETING", portal="zonajobs", url="https://z/9").to_dict(),
                                   av(titulo="Redactor", portal="zonajobs").to_dict()]})]
    ofertas, cont = consolidar.preparar(YO, archivos, vistos={})
    assert len(ofertas) == 2 and cont["duplicadas"] == 1
    assert ofertas[0]["tambien_en"] == {"zonajobs"}
    ofertas, cont = consolidar.preparar(YO, archivos, vistos={bandeja.clave("Acme", "Redactor"): {}})
    assert len(ofertas) == 1 and cont["ya_mandadas"] == 1


def test_top5_variado():
    nuevas = [{"aviso": av(portal="computrabajo", titulo=f"C{i}")} for i in range(6)] + \
             [{"aviso": av(portal="linkedin", titulo="L")}, {"aviso": av(portal="bumeran", titulo="B")}]
    top = consolidar.top_variado(nuevas)
    assert len(top) == 5 and {o["aviso"].portal for o in top} == {"computrabajo", "linkedin", "bumeran"}
    sec = [{"aviso": av(portal="zonajobs", titulo=f"Prensa {i}"), "area": 1} for i in range(4)]
    pri = [{"aviso": av(portal="linkedin", titulo=f"Marketing {i}"), "area": 0} for i in range(3)]
    top = consolidar.top_variado(sec + pri)
    assert [o["area"] for o in top] == [0, 0, 0, 1, 1]                    # principales primero


def test_resumen_portales_que_fallan_o_no_llegan():
    hoy = dt.date(2026, 12, 16)
    archivos = [(None, {"portal": "bumeran", "fecha": "2026-12-16", "estado": "ok", "encontrados": 0, "avisos": []}),
                (None, {"portal": "linkedin", "fecha": "2026-12-16", "estado": "error", "errores": ["HTTP 429"]}),
                (None, {"portal": "weremoto", "fecha": "2026-12-15", "estado": "ok", "encontrados": 4})]
    est = consolidar.estado_portales(archivos, ["computrabajo", "bumeran", "linkedin"], hoy)
    estados = {(f["portal"], f["tarde"]): f["estado"] for f in est}
    assert estados[("computrabajo", False)] == "no llegó"
    assert estados[("weremoto", True)] == "ok"
    assert consolidar.hubo_falla(est)
    _, cuerpo = consolidar.armar_resumen(YO, hoy, [], est, {}, "sin filas nuevas", None)
    assert "Computrabajo: NO LLEGÓ" in cuerpo and "LinkedIn: FALLÓ" in cuerpo and "HTTP 429" in cuerpo
    assert "Bumeran: trajo 0" in cuerpo and "llegó tarde, del 15/12" in cuerpo
    sin_falla = consolidar.estado_portales(archivos[:1], ["bumeran"], hoy)
    assert not consolidar.hubo_falla(sin_falla)           # nada nuevo y nada falló -> no se manda


def test_linkedin_pasa_a_navegador_si_bloquea_al_abrir(monkeypatch):
    from scraper import rutina_portal
    from scraper.portales.base import PortalError
    monkeypatch.setattr(rutina_portal.time, "sleep", lambda s: None)

    class Bloquea:
        bloqueado = False
        def abrir(self, a):
            self.bloqueado = True
            raise PortalError("LinkedIn bloqueó (HTTP 429)")

    class Abre:
        def abrir(self, a):
            a.descripcion, a.vigente = "texto", True
            return True

    info = {"errores": [], "link_vencido_o_404": 0, "link_sin_verificar": 0, "prueba": True, "lectura": "directa"}
    cambios = []
    def a_navegador(viejo):
        cambios.append(viejo)
        info["lectura"] = "navegador"
        return Abre()
    cands = [av(portal="linkedin", titulo=f"Marketing {i}") for i in range(3)]
    listos, inst = rutina_portal._abrir_y_verificar("linkedin", Bloquea(), cands, {}, YO, info, a_navegador)
    assert len(listos) == 3 and isinstance(inst, Abre) and len(cambios) == 1 and not info["errores"]
