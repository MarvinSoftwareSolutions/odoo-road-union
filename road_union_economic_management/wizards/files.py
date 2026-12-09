# -*- coding: utf-8 -*-
"""Apertura de los Excel que suben los usuarios."""
from io import BytesIO

from odoo import _
from odoo.exceptions import UserError


def open_workbook(content, expected):
    """Abre el Excel subido (bytes) o explica qué archivo se espera.

    `expected` describe el archivo en palabras de quien lo sube; sin esto un
    PDF o un .xls viejo terminaban en una traza técnica en inglés.
    """
    try:
        import openpyxl
    except ImportError:
        raise UserError(_('La librería openpyxl no está instalada.'))
    try:
        return openpyxl.load_workbook(BytesIO(content), data_only=True)
    except Exception:
        raise UserError(_(
            'No se pudo abrir el archivo como Excel (.xlsx).\n'
            'Se espera %s.\n'
            'Si el archivo es .xls, .csv o PDF, abrilo y guardalo como '
            '"Libro de Excel (.xlsx)" antes de subirlo.') % expected)
