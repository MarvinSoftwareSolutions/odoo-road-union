# -*- coding: utf-8 -*-
import base64
import re
import unicodedata
from datetime import datetime

from odoo import models, fields, api, _
from odoo.exceptions import UserError

from .amounts import parse_amount
from .files import open_workbook

MONTH_SELECTION = [
    ('01', 'Enero'), ('02', 'Febrero'), ('03', 'Marzo'), ('04', 'Abril'),
    ('05', 'Mayo'), ('06', 'Junio'), ('07', 'Julio'), ('08', 'Agosto'),
    ('09', 'Septiembre'), ('10', 'Octubre'), ('11', 'Noviembre'), ('12', 'Diciembre'),
]


def _digits(value):
    return ''.join(ch for ch in str(value or '') if ch.isdigit())


def _norm_name(value):
    """'Sosa de Agüero, Nélida' -> 'SOSA DE AGUERO NELIDA', para comparar
    nombres que vienen de fuentes distintas."""
    text = unicodedata.normalize('NFKD', str(value or ''))
    text = ''.join(ch for ch in text if not unicodedata.combining(ch)).upper()
    return ' '.join(re.sub(r'[^A-Z0-9]+', ' ', text).split())


def _unreadable_amounts_error(errores):
    """UserError para los importes que no se pudieron leer: el archivo se
    rechaza entero, nombrando cada fila."""
    return UserError(_(
        'No se pudo leer el importe de %(n)s fila(s), así que no se importó '
        'nada:\n\n%(filas)s\n\nEscribí esos importes como número (por ejemplo '
        '20740,50) y volvé a importar.'
    ) % {'n': len(errores), 'filas': '\n'.join(errores[:20])
         + ('\n...' if len(errores) > 20 else '')})


class CajaResponseImportWizard(models.TransientModel):
    _name = 'caja.response.import.wizard'
    _description = 'Importar respuesta de la Caja de Jubilaciones (descontado real)'

    state = fields.Selection([
        ('step1', 'Carga'),
        ('step2', 'Preview'),
        ('step3', 'Resultado'),
    ], default='step1')

    file_data = fields.Binary(string='Archivo Excel de la Caja', attachment=False)
    file_name = fields.Char(string='Nombre del archivo')

    # El período sale de la columna "Período" del archivo (p. ej. 202606);
    # queda editable por si hay que corregirlo.
    date_month = fields.Selection(MONTH_SELECTION, string='Mes')
    date_year = fields.Selection(
        selection=lambda self: [(str(y), str(y)) for y in
                                reversed(range(datetime.now().year - 5,
                                               datetime.now().year + 2))],
        string='Año')

    preview_line_ids = fields.One2many(
        'caja.response.import.preview', 'wizard_id', string='Preview')
    total_ok = fields.Integer(string='Para actualizar', readonly=True)
    total_sin_cuenta = fields.Integer(string='Sin cuenta del mes', readonly=True)
    total_confirmadas = fields.Integer(string='Cuenta confirmada (no se toca)', readonly=True)
    total_no_match = fields.Integer(string='Sin afiliado', readonly=True)
    total_descontado = fields.Float(string='Total descontado', readonly=True)
    warning_message = fields.Text(string='Advertencias', readonly=True)

    result_message = fields.Text(string='Resultado', readonly=True)

    # Lo que cambia entre organismos (el wizard de META 4 hereda de este y
    # redefine estos tres atributos y _parse_file)
    _target_field = 'pension_fund'
    _source_label = 'la Caja'
    _preview_model = 'caja.response.import.preview'

    def _id_benefit_candidates(self, value):
        """ID/BENEFICIO a probar, en orden, a partir del dato del archivo."""
        return [value] if value else []

    def _parse_file(self, content):
        """Devuelve (período 'AAAAMM' o None, {cuil: datos}, repetidas) del
        Excel de la Caja. `repetidas` son los nombres de las filas idénticas
        a una anterior, que no se suman.

        Columnas: Período | Código AIL | Nro Transacción | Nro Operación |
                  Beneficio | Nombre | Cuil | Descontado | Solicitado | Estado
        """
        wb = open_workbook(content, _(
            'el Excel de respuesta de la Caja de Jubilaciones, con las columnas '
            'Período, Código AIL, Nro Transacción, Nro Operación, Beneficio, '
            'Nombre, Cuil, Descontado, Solicitado y Estado'))
        periodo = None
        by_cuil = {}
        vistas, repetidas, errores = set(), [], []
        for numero, row in enumerate(wb.active.iter_rows(min_row=2, values_only=True), start=2):
            if not row or all(v is None for v in row):
                continue
            row = tuple(row) + (None,) * 10
            cuil = _digits(row[6])
            if not cuil:
                continue
            # Una fila idéntica a otra (mismo código, operación e importes) no
            # es un segundo descuento: se toma una vez y se advierte
            clave = tuple('' if v is None else str(v).strip() for v in row[:10])
            if clave in vistas:
                repetidas.append(str(row[5] or cuil).strip())
                continue
            vistas.add(clave)
            periodo = periodo or _digits(row[0])
            entry = by_cuil.setdefault(cuil, {
                'nombre': str(row[5] or '').strip(),
                'id_benefit': '',
                'descontado': 0.0,
                'solicitado': 0.0,
            })
            # Un afiliado puede venir en varias filas (códigos AIL 1990/1991):
            # se suman
            for campo, etiqueta, valor in (('descontado', 'Descontado', row[7]),
                                           ('solicitado', 'Solicitado', row[8])):
                try:
                    entry[campo] += parse_amount(valor)
                except ValueError:
                    errores.append(_('Fila %(fila)s, %(nombre)s: %(columna)s "%(valor)s"') % {
                        'fila': numero, 'nombre': entry['nombre'] or cuil,
                        'columna': etiqueta, 'valor': valor})
        if errores:
            raise _unreadable_amounts_error(errores)
        return periodo, by_cuil, repetidas

    def _affiliates_by_name(self):
        """Afiliados por nombre normalizado, en los dos órdenes: los organismos
        informan "APELLIDO NOMBRE" y acá se guarda "Nombre Apellido"."""
        index = {}
        Affiliate = self.env['affiliation.affiliate']
        for affiliate in Affiliate.search([]):
            first, last = affiliate.first_name or '', affiliate.last_name or ''
            for clave in {_norm_name('%s %s' % (last, first)), _norm_name('%s %s' % (first, last))}:
                if clave:
                    index[clave] = index.get(clave, Affiliate) | affiliate
        return index

    def _match_by_name(self, index, nombre):
        """(afiliado, otros) para un nombre del archivo cuyo CUIL no está en
        ninguna ficha.

        El nombre solo identifica a quien no tiene CUIL cargado: si lo tiene y
        es otro, el dato fuerte dice que es otra persona. `otros` son esos
        afiliados de igual nombre y otro CUIL, para avisar. Si dos afiliados
        sin CUIL comparten el nombre, no identifica a ninguno."""
        Affiliate = self.env['affiliation.affiliate']
        candidatos = index.get(_norm_name(nombre), Affiliate)
        sin_cuil = candidatos.filtered(lambda a: not _digits(a.vat))
        if len(sin_cuil) == 1:
            return sin_cuil, Affiliate
        return Affiliate, candidatos - sin_cuil

    # Qué tan fuerte es cada forma de identificar, para elegir entre dos filas
    # del archivo que caen en el mismo afiliado
    _MATCH_PRIORITY = {'cuil': 0, 'id_benefit': 1, 'nombre': 2}

    def action_parse_file(self):
        """Paso 1 -> 2: parsear el archivo de respuesta y armar el preview."""
        self.ensure_one()
        if not self.file_data:
            raise UserError(_('Debe seleccionar el archivo de respuesta.'))

        periodo, by_cuil, repetidas = self._parse_file(base64.b64decode(self.file_data))
        if not by_cuil:
            raise UserError(_(
                'No se encontraron filas con CUIL en el archivo. Se espera el Excel '
                'de respuesta de la Caja, con el CUIL en la séptima columna.'))

        if periodo and len(periodo) == 6:
            self.date_year = periodo[:4]
            self.date_month = periodo[4:6]
        if not self.date_month or not self.date_year:
            raise UserError(_('No pude deducir el período del archivo; '
                              'seleccioná mes y año manualmente.'))

        Affiliate = self.env['affiliation.affiliate']
        Account = self.env['affiliate.payment_account']
        Preview = self.env[self._preview_model]

        # 1) A quién corresponde cada fila
        por_nombre = None
        otro_cuil = []
        lines = []
        for cuil, entry in by_cuil.items():
            match_by = 'cuil'
            affiliate = Affiliate.search(
                [('vat', 'in', [cuil, '%s-%s-%s' % (cuil[:2], cuil[2:10], cuil[10:])])],
                limit=1)
            for id_benefit in self._id_benefit_candidates(entry.get('id_benefit')):
                if affiliate:
                    break
                match_by = 'id_benefit'
                affiliate = Affiliate.search(
                    [('id_benefit', '=', id_benefit)], limit=1)
            if not affiliate:
                if por_nombre is None:
                    por_nombre = self._affiliates_by_name()
                match_by = 'nombre'
                affiliate, otros = self._match_by_name(por_nombre, entry['nombre'])
                if not affiliate and otros:
                    otro_cuil.append(_('%(nombre)s (CUIL %(cuil)s en el archivo; '
                                       '%(ficha)s en la ficha)') % {
                        'nombre': entry['nombre'], 'cuil': cuil,
                        'ficha': ', '.join(o.vat for o in otros)})
            lines.append({'cuil': cuil, 'entry': entry, 'affiliate': affiliate,
                          'match_by': match_by if affiliate else False})

        # 2) Dos filas que caen en el mismo afiliado no se pisan ni se suman:
        #    vale la identificada por el dato más fuerte y la otra se advierte
        elegida = {}
        for line in lines:
            if not line['affiliate']:
                continue
            actual = elegida.get(line['affiliate'].id)
            if actual is None or (self._MATCH_PRIORITY[line['match_by']]
                                  < self._MATCH_PRIORITY[actual['match_by']]):
                elegida[line['affiliate'].id] = line
        mismo_afiliado = []
        solo_por_nombre = [line['entry']['nombre'] for line in elegida.values()
                           if line['match_by'] == 'nombre']

        # 3) Estado de cada fila
        self.preview_line_ids.unlink()
        counters = {'ok': 0, 'sin_cuenta': 0, 'confirmada': 0, 'no_match': 0,
                    'repetida': 0}
        total_descontado = 0.0
        for line in lines:
            affiliate, entry = line['affiliate'], line['entry']
            account = affiliate and Account.search([
                ('affiliate_id', '=', affiliate.id),
                ('date_month', '=', self.date_month),
                ('date_year', '=', self.date_year),
            ], limit=1)

            if not affiliate:
                status = 'no_match'
            elif elegida[affiliate.id] is not line:
                status = 'repetida'
                mismo_afiliado.append(_('%(nombre)s (CUIL %(cuil)s, %(importe).2f)') % {
                    'nombre': entry['nombre'], 'cuil': line['cuil'],
                    'importe': entry['descontado']})
            elif not account:
                status = 'sin_cuenta'
            elif account.state == 'confirmed':
                status = 'confirmada'
            else:
                status = 'ok'
                total_descontado += entry['descontado']
            counters[status] += 1

            Preview.create({
                'wizard_id': self.id,
                'cuil': line['cuil'],
                'nombre_archivo': entry['nombre'],
                'affiliate_id': affiliate.id if affiliate else False,
                'account_id': account.id if account else False,
                'descontado': entry['descontado'],
                'solicitado': entry['solicitado'],
                'status': status,
                'match_by': line['match_by'],
            })

        avisos = []
        if repetidas:
            avisos.append(_(
                'El archivo trae %(n)s línea(s) idéntica(s) a otra, que se tomaron '
                'una sola vez: %(quienes)s. Si correspondía sumarlas, corregí el '
                'importe a mano en la cuenta del afiliado.'
            ) % {'n': len(repetidas), 'quienes': ', '.join(repetidas)})
        if mismo_afiliado:
            avisos.append(_(
                'Estas filas corresponden a un afiliado que ya tiene otra fila en '
                'el archivo y no se cargan: %(quienes)s. Si el importe correspondía, '
                'sumalo a mano en la cuenta del afiliado.'
            ) % {'quienes': '; '.join(mismo_afiliado)})
        if otro_cuil:
            avisos.append(_(
                'Sin identificar, aunque el nombre coincide con un afiliado que '
                'tiene otro CUIL cargado: %(quienes)s. Si es la misma persona, '
                'corregí el CUIL en la ficha y volvé a importar.'
            ) % {'quienes': '; '.join(otro_cuil)})
        if solo_por_nombre:
            avisos.append(_(
                'Identificados solo por nombre, porque no tienen CUIL cargado: '
                '%(quienes)s. Revisá que sean la persona correcta.'
            ) % {'quienes': ', '.join(solo_por_nombre)})

        self.write({
            'state': 'step2',
            'total_ok': counters['ok'],
            'total_sin_cuenta': counters['sin_cuenta'],
            'total_confirmadas': counters['confirmada'],
            'total_no_match': counters['no_match'],
            'total_descontado': total_descontado,
            'warning_message': '\n\n'.join(avisos) or False,
        })
        return self._reopen()

    def action_confirm_import(self):
        """Paso 2 -> 3: volcar lo descontado en el campo del organismo
        (CAJA DE JUBILACIONES o META 4).

        La diferencia solicitado-descontado no se toca: queda en el saldo
        final del mes y pasa como saldo inicial al mes siguiente (así lo
        maneja administración). La liquidación a proveedores tampoco cambia:
        se les paga lo solicitado.
        """
        self.ensure_one()
        updated = 0
        for line in self.preview_line_ids.filtered(lambda l: l.status == 'ok'):
            line.account_id[self._target_field] = line.descontado
            updated += 1

        skipped = len(self.preview_line_ids) - updated
        self.write({
            'state': 'step3',
            'result_message': _(
                'Se actualizaron %(updated)s cuentas de %(month)s/%(year)s con lo '
                'descontado por %(source)s.\n'
                'Omitidas: %(skipped)s (sin afiliado, sin cuenta del mes, cuenta '
                'confirmada o afiliado con otra fila en el archivo).\n\n'
                'La diferencia entre lo solicitado y lo descontado queda en el '
                'saldo final y pasa al mes siguiente.'
            ) % {'updated': updated, 'month': self.date_month,
                 'year': self.date_year, 'skipped': skipped,
                 'source': self._source_label}
            + ('\n\n' + self.warning_message if self.warning_message else ''),
        })
        return self._reopen()

    def action_back(self):
        self.write({'state': 'step1'})
        return self._reopen()

    def _reopen(self):
        return {
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
        }


class CajaResponseImportPreview(models.TransientModel):
    _name = 'caja.response.import.preview'
    _description = 'Línea de preview del import de la Caja'

    wizard_id = fields.Many2one('caja.response.import.wizard', required=True,
                                ondelete='cascade')
    cuil = fields.Char(string='CUIL')
    nombre_archivo = fields.Char(string='Nombre (archivo)')
    affiliate_id = fields.Many2one('affiliation.affiliate', string='Afiliado')
    account_id = fields.Many2one('affiliate.payment_account', string='Cuenta')
    descontado = fields.Float(string='Descontado')
    solicitado = fields.Float(string='Solicitado')
    diferencia = fields.Float(string='Diferencia', compute='_compute_diferencia')
    status = fields.Selection([
        ('ok', 'OK'),
        ('sin_cuenta', 'Sin cuenta del mes'),
        ('confirmada', 'Cuenta confirmada'),
        ('no_match', 'Sin afiliado'),
        ('repetida', 'Afiliado con otra fila'),
    ], string='Estado')
    match_by = fields.Selection([
        ('cuil', 'CUIL'),
        ('id_benefit', 'ID/BENEFICIO'),
        ('nombre', 'Nombre'),
    ], string='Identificado por')

    @api.depends('descontado', 'solicitado')
    def _compute_diferencia(self):
        for line in self:
            line.diferencia = line.solicitado - line.descontado
