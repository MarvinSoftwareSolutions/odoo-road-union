# -*- coding: utf-8 -*-
from datetime import datetime

from odoo import _, api, fields, models
from odoo.exceptions import UserError

MONTHS = [
    ('01', 'Enero'), ('02', 'Febrero'), ('03', 'Marzo'), ('04', 'Abril'),
    ('05', 'Mayo'), ('06', 'Junio'), ('07', 'Julio'), ('08', 'Agosto'),
    ('09', 'Septiembre'), ('10', 'Octubre'), ('11', 'Noviembre'), ('12', 'Diciembre'),
]


class OpenMonthWizard(models.TransientModel):
    _name = 'open.month.wizard'
    _description = 'Abrir un mes para todo el padrón'

    @api.model
    def _get_year_selection(self):
        current_year = datetime.now().year
        return [(str(year), str(year)) for year in
                reversed(range(current_year - 5, current_year + 2))]

    date_month = fields.Selection(
        MONTHS, string='Mes', required=True,
        default=lambda self: datetime.now().strftime('%m'))
    date_year = fields.Selection(
        selection=_get_year_selection, string='Año', required=True,
        default=lambda self: str(datetime.now().year))
    state = fields.Selection([('choose', 'Elegir'), ('done', 'Hecho')], default='choose')
    affiliate_count = fields.Integer(string='Afiliados que llevan cuenta', compute='_compute_counts')
    existing_count = fields.Integer(string='Cuentas que ya existen ese mes', compute='_compute_counts')
    result_message = fields.Text(string='Resultado', readonly=True)

    @api.depends('date_month', 'date_year')
    def _compute_counts(self):
        Account = self.env['affiliate.payment_account']
        for wizard in self:
            wizard.affiliate_count = len(Account._affiliates_with_monthly_account())
            wizard.existing_count = Account.search_count([
                ('date_month', '=', wizard.date_month),
                ('date_year', '=', wizard.date_year),
            ]) if wizard.date_month and wizard.date_year else 0

    def action_open_month(self):
        self.ensure_one()
        if not self.env.user.has_group('union_affiliation.group_affiliation_write'):
            raise UserError(_('Abrir un mes requiere permiso de escritura en afiliación.'))
        result = self.env['affiliate.payment_account'].create_monthly_records_for_all_affiliates(
            self.date_month, self.date_year)
        periodo = '%s/%s' % (self.date_month, self.date_year)
        lines = [
            _('Mes %s') % periodo,
            _('Cuentas creadas: %d') % result['created'],
            _('Ya existían (no se tocaron): %d') % result['skipped'],
        ]
        if result['errors']:
            lines.append('')
            lines.append(_('No se pudo crear la cuenta de %d afiliados:') % len(result['errors']))
            lines.extend(' - %s' % e for e in result['errors'])
        self.write({'state': 'done', 'result_message': '\n'.join(lines)})
        return {
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
        }

    def action_view_accounts(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Cuentas %s/%s') % (self.date_month, self.date_year),
            'res_model': 'affiliate.payment_account',
            'view_mode': 'tree,form',
            'domain': [('date_month', '=', self.date_month), ('date_year', '=', self.date_year)],
        }
