"""19.0.0.3.0: headers of the DMA Arabic operator form ("completion Report-DMA" sheet).

The template data is noupdate (managers may edit it): headers are only added to a column
that doesn't have them yet; nothing a manager wrote is removed.
"""
from odoo import SUPERUSER_ID, api

from odoo.addons.dma_field_reports.models.dma_fr_seed import add_form_headers


def migrate(cr, version):
    add_form_headers(api.Environment(cr, SUPERUSER_ID, {}))
