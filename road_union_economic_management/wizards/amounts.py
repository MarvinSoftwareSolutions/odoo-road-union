# -*- coding: utf-8 -*-
"""Lectura de importes que vienen como texto en los archivos de terceros."""
import re


def parse_amount(value, decimal=None):
    """Convierte un importe de un archivo a float, o levanta ValueError.

    Nunca adivina: un texto que admite dos lecturas ("20.740" puede ser
    veinte mil o veinte con setenta y cuatro) o que no es un número ("s/d")
    se rechaza, para que quien importa lo vea en vez de cargar otro importe.

    Una celda vacía o un guion valen 0. `decimal=','` indica que el formato
    del archivo fija la coma como separador decimal (META 4), y entonces
    "392,000" no es ambiguo.
    """
    if value is None:
        return 0.0
    if isinstance(value, bool):
        raise ValueError(value)
    if isinstance(value, (int, float)):
        return float(value)

    text = re.sub(r'[\s ]', '', str(value))
    if text in ('', '-'):
        return 0.0
    sign = -1.0 if text.startswith('-') else 1.0
    body = text.lstrip('-').lstrip('$')

    if re.fullmatch(r'\d+', body):
        number = body
    elif re.fullmatch(r'\d{1,3}(\.\d{3})+,\d+', body):
        # 1.234,56
        number = body.replace('.', '').replace(',', '.')
    elif re.fullmatch(r'\d{1,3}(,\d{3})+\.\d+', body):
        # 1,234.56
        number = body.replace(',', '')
    elif re.fullmatch(r'\d{1,3}(\.\d{3}){2,}', body):
        # 1.234.567
        number = body.replace('.', '')
    elif re.fullmatch(r'\d+,\d+', body):
        if decimal != ',' and re.fullmatch(r'\d{1,3},\d{3}', body):
            raise ValueError(value)
        number = body.replace(',', '.')
    elif re.fullmatch(r'\d+\.\d+', body):
        if decimal == ',' or re.fullmatch(r'\d{1,3}\.\d{3}', body):
            raise ValueError(value)
        number = body
    else:
        raise ValueError(value)
    return sign * float(number)
