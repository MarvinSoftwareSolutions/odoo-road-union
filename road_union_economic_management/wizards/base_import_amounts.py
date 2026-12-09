# -*- coding: utf-8 -*-
from odoo import _, models
from odoo.addons.base_import.models.base_import import ImportValidationError

from .amounts import parse_amount

# Modelos cuyos importes se cargan por la pantalla "Importar registros".
STRICT_AMOUNT_MODELS = (
    'affiliate.payment_account',
    'affiliate.class.basic',
    'affiliate.class.basic.history',
)


class Import(models.TransientModel):
    _inherit = 'base_import.import'

    def _parse_float_from_data(self, data, index, name, options):
        """Lee los importes de los modelos del sindicato con el lector estricto.

        La lectura estándar aplica los separadores elegidos en las opciones
        del import, y con los de fábrica "20.740" entra como 20,74 sin
        aviso. Acá un importe ambiguo o ilegible rechaza el archivo
        nombrando la columna, la fila y el valor.
        """
        if self.res_model not in STRICT_AMOUNT_MODELS:
            return super()._parse_float_from_data(data, index, name, options)

        first_row = 2 if options.get('has_headers') else 1
        for num, line in enumerate(data):
            value = (line[index] or '').strip()
            if not value:
                line[index] = value
                continue
            try:
                line[index] = repr(parse_amount(value))
            except ValueError:
                raise ImportValidationError(
                    _('Columna %s, fila %d: no se puede leer el importe "%s". '
                      'Escribilo sin separador de miles (20740 o 20740,50) '
                      'o con los dos separadores (20.740,00).')
                    % (name, num + first_row, value),
                    field=name)
