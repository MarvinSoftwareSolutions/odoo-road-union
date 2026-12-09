# -*- coding: utf-8 -*-
from odoo import models, fields, _

from .amounts import parse_amount
from .caja_response_import import _digits, _unreadable_amounts_error


class Meta4ResponseImportWizard(models.TransientModel):
    """Mismo flujo que el import de la Caja; cambia el formato del archivo
    (TXT de ancho fijo) y el campo destino (META 4)."""
    _name = 'meta4.response.import.wizard'
    _inherit = 'caja.response.import.wizard'
    _description = 'Importar respuesta de META 4 (descontado real)'

    _target_field = 'meta4'
    _source_label = 'META 4'
    _preview_model = 'meta4.response.import.preview'

    file_data = fields.Binary(string='Archivo TXT de META 4', attachment=False)
    preview_line_ids = fields.One2many(
        'meta4.response.import.preview', 'wizard_id', string='Preview')

    def _id_benefit_candidates(self, value):
        # META 4 informa el ID/BENEFICIO seguido de uno o dos dígitos propios
        # (p. ej. 1126145571 para el beneficio 112614557)
        if not value:
            return []
        return [v for v in (value[:-1], value[:-2], value) if v]

    def _parse_file(self, content):
        """Devuelve (período 'AAAAMM' o None, {cuil: datos}, repetidas) del TXT de META 4.

        Ancho fijo, una línea por afiliado y concepto:
          [0:13]    ID/BENEFICIO + uno o dos dígitos del organismo
          [13:19]   concepto (p. ej. 8522)
          [19:33]   importe descontado, con coma decimal (35392,0000)
          [33:73]   apellido
          [73:113]  nombre
          [113:143] códigos internos del organismo
          [143:]    fecha AAAAMMDD + CUIL (11 dígitos), pegados

        El archivo tiene que ser el descargado de la página, sin abrir con
        Excel: Excel pasa la última columna a notación científica y se pierde
        el CUIL.
        """
        try:
            text = content.decode('utf-8')
        except UnicodeDecodeError:
            text = content.decode('latin-1')

        periodo = None
        by_cuil = {}
        vistas, repetidas, errores = set(), [], []
        for numero, line in enumerate(text.splitlines(), start=1):
            tail = _digits(line[143:])
            if len(tail) != 19:
                continue
            # Una línea idéntica a otra no es un segundo concepto: se toma una
            # vez y se advierte
            if line.rstrip() in vistas:
                repetidas.append(('%s %s' % (line[33:73].strip(), line[73:113].strip())).strip())
                continue
            vistas.add(line.rstrip())
            cuil = tail[8:]
            periodo = periodo or tail[:6]
            entry = by_cuil.setdefault(cuil, {
                # El afiliado se guarda como "Nombre Apellido"
                'nombre': ('%s %s' % (line[73:113].strip(), line[33:73].strip())).strip(),
                'id_benefit': line[0:13].strip(),
                'descontado': 0.0,
                'solicitado': 0.0,
            })
            # Si un afiliado viene en más de un concepto, se suman
            try:
                # El formato fija la coma como separador decimal (35392,0000)
                entry['descontado'] += parse_amount(line[19:33], decimal=',')
            except ValueError:
                errores.append(_('Línea %(fila)s, %(nombre)s: importe "%(valor)s"') % {
                    'fila': numero, 'nombre': entry['nombre'] or cuil,
                    'valor': line[19:33].strip()})
        if errores:
            raise _unreadable_amounts_error(errores)
        return periodo, by_cuil, repetidas


class Meta4ResponseImportPreview(models.TransientModel):
    _name = 'meta4.response.import.preview'
    _inherit = 'caja.response.import.preview'
    _description = 'Línea de preview del import de META 4'

    wizard_id = fields.Many2one('meta4.response.import.wizard', required=True,
                                ondelete='cascade')
