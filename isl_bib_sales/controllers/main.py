import base64
import io

from PIL import Image

from odoo import http
from odoo.http import request
from odoo.tools.pdf import merge_pdf


class IslTripDocuments(http.Controller):

    def _isl_documents_pdf(self, pickings):
        """Each stop's documents in stop order. Every report is rendered once for all stops (one PDF engine
        run per document type instead of one per stop) and split back per record."""
        Report = request.env['ir.actions.report']
        documents = [(picking, picking._isl_trip_documents()) for picking in pickings]
        to_render = {}
        for _picking, docs in documents:
            for report, records in docs:
                if report:
                    to_render.setdefault(report, request.env[records._name])
                    to_render[report] |= records
        rendered = {}
        for report, records in to_render.items():
            streams = Report._render_qweb_pdf_prepare_streams(report, {}, res_ids=records.ids)
            if set(records.ids) <= set(streams) and all(streams[i]['stream'] for i in records.ids):
                rendered.update({(report, i): streams[i]['stream'].getvalue() for i in records.ids})
            else:  # the report could not be split per record: render one by one
                for record in records:
                    rendered[(report, record.id)] = Report._render_qweb_pdf(report, record.ids)[0]
        pdfs = []
        for _picking, docs in documents:
            for report, records in docs:
                if report:
                    pdfs.extend(rendered[(report, record.id)] for record in records)
                    continue
                for attachment in records:
                    data = base64.b64decode(attachment.datas or b'')
                    if attachment.mimetype == 'application/pdf':
                        pdfs.append(data)
                    else:
                        buffer = io.BytesIO()
                        Image.open(io.BytesIO(data)).convert('RGB').save(buffer, format='PDF')
                        pdfs.append(buffer.getvalue())
        return merge_pdf(pdfs) if pdfs else None

    def _isl_pdf_response(self, pdf, name):
        filename = '%s - Documents.pdf' % name.replace('/', '-')
        return request.make_response(pdf, headers=[
            ('Content-Type', 'application/pdf'),
            ('Content-Length', len(pdf)),
            ('Content-Disposition', http.content_disposition(filename, disposition_type='inline')),
        ])

    @http.route('/isl_bib_sales/trip_documents/<int:picking_id>', type='http', auth='user')
    def trip_documents(self, picking_id):
        """One PDF with the delivery's invoice, Mushok (6.3 or 6.5) and customer PO."""
        picking = request.env['stock.picking'].browse(picking_id).exists()
        if not picking:
            raise request.not_found()
        picking.check_access('read')
        if picking.isl_last_trip_id.isl_trip_status not in ('scheduled', 'in_transit', 'completed') \
                and picking.batch_id.isl_trip_status not in ('scheduled', 'in_transit', 'completed'):
            raise request.not_found()
        pdf = self._isl_documents_pdf(picking)
        if not pdf:
            raise request.not_found()
        return self._isl_pdf_response(pdf, picking.name)

    @http.route('/isl_bib_sales/trip_documents/batch/<int:batch_id>', type='http', auth='user')
    def trip_documents_batch(self, batch_id):
        """One PDF with the documents of every stop of the trip, in stop order."""
        batch = request.env['stock.picking.batch'].browse(batch_id).exists()
        if not batch:
            raise request.not_found()
        batch.check_access('read')
        if batch.isl_trip_status not in ('scheduled', 'in_transit', 'completed'):
            raise request.not_found()
        pdf = self._isl_documents_pdf(batch.picking_ids.sorted(lambda p: (p.batch_sequence, p.id)))
        if not pdf:
            raise request.not_found()
        return self._isl_pdf_response(pdf, batch.name)
