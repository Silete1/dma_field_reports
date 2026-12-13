"""No IMSMA data at all (no connection, no package): check, fix and export still give the maXML file."""
import base64
import io
import zipfile

from lxml import etree

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from .test_flow import ROWS, _workbook


@tagged("post_install", "-at_install", "dma_fr")
class TestOffline(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # no IMSMA data: no current source, no reference lists
        cls.env["dma.fr.source"].search([]).write({"is_current": False})
        for model in ("dma.fr.ref.org", "dma.fr.ref.place", "dma.fr.ref.location", "dma.fr.ref.task",
                      "dma.fr.ref.idusage"):
            cls.env[model].with_context(active_test=False).search([]).unlink()
        cls.env["dma.fr.value.map"].search([("origin", "=", "learned")]).unlink()
        cls.template = cls.env.ref("dma_field_reports.template_eore")
        cls.office = cls.env.ref("dma_field_reports.office_dma_hq")
        att = cls.env["ir.attachment"].create({"name": "ANB-1.docx", "datas": base64.b64encode(b"report one")})
        cls.batch = cls.env["dma.fr.batch"].create({
            "template_id": cls.template.id, "office_id": cls.office.id,
            "source_file": base64.b64encode(_workbook(ROWS)), "source_filename": "eore.xlsx",
            "attachment_ids": [(6, 0, att.ids)]})

    def cell(self, row, name):
        return self.batch.cell_ids.filtered(lambda c: c.excel_row == row and c.field_id.name == name)

    def test_offline_check_fix_export(self):
        b = self.batch
        self.assertFalse(self.env["dma.fr.source"].current())
        b.action_check()  # no "No IMSMA data is loaded" any more
        self.assertEqual(b.row_count, 2)
        self.assertEqual(b.source_stamp, "offline")
        # IMSMA-only knowledge is not an error: kept as written
        self.assertEqual(self.cell(6, "Funded by").code, "not_checked")
        self.assertEqual(self.cell(6, "Organisation").code, "org_by_name")
        self.assertFalse(self.cell(6, "City / town / village").code)
        self.assertFalse(b.location_request_ids)
        # file checks still run
        self.assertEqual(self.cell(7, "Latitude").code, "latlon_swapped")
        self.assertEqual(self.cell(7, "MAC owner").code, "required")
        self.assertEqual(self.cell(6, "Latitude").code, "from_mgrs")

        # fix in Odoo as usual
        lat = self.cell(7, "Latitude")
        lon = self.cell(7, "Longitude")
        lat.override, lon.override = "33.879166", "42.605468"
        self.cell(7, "MAC owner").override = "RMAC-N"
        b.action_check()
        self.assertEqual(b.error_count, 0, b.cell_ids.filtered(lambda c: c.state == "error").mapped("message"))
        self.assertEqual(b.state, "ready")

        # the form GUID is the one thing IMSMA must be told: asked for clearly
        self.template.offline_form_guid = False
        with self.assertRaises(UserError):
            b.action_export()
        self.template.write({"offline_form_guid": "c0a8-test-eore", "offline_form_version": "23"})
        self.env["dma.fr.counter"].search([("id_type", "=", "Education")]).unlink()
        with self.assertRaises(UserError):  # no counter: ids from 1 would clash with IMSMA's reports
            b.action_export()
        self.env["dma.fr.counter"].create({"id_type": "Education", "last_number": 75000})
        b.action_export()
        self.assertEqual(b.state, "exported")
        export = b.export_ids.filtered(lambda e: e.kind == "reports")
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(export.file))) as z:
            names = z.namelist()
            self.assertIn("README.txt", names)
            self.assertIn("WITHOUT IMSMA data", z.read("README.txt").decode())
            # IMSMA takes attachments from its server folder only: the README says to copy them first
            self.assertIn("FIRST, ON THE IMSMA SERVER", z.read("README.txt").decode())
            # ...and the zip carries the script that does that copy (a Windows batch file, CRLF)
            script = z.read("COPY-ATTACHMENTS-TO-IMSMA.bat").decode("ascii")
            self.assertIn(r'copy /Y "%SRC%\*" "%DEST%\"', script)
            self.assertIn(r"C:\IMSMAng\server\attachments", script)
            self.assertNotIn("\n", script.replace("\r\n", ""))
            xmls = sorted(n for n in names if n.startswith("xml/"))
            self.assertEqual(len(xmls), 2)
            self.assertTrue(any(n.startswith("attachments/") for n in names))
            root = etree.fromstring(z.read(xmls[0]))
        ids = sorted(b.row_ids.mapped("object_localid"))
        self.assertEqual(ids[0], f"Education-{self.office.code}-75001")
        text = etree.tostring(root, encoding="unicode")
        self.assertIn('reportGUID="c0a8-test-eore"', text)
        self.assertIn("<Version>23</Version>", text)
        # organisation by name only, place in the comments, funded-by value as written
        org = root.find(".//MREOrganisation")
        self.assertEqual(org.findtext("OrganisationName"), "NPA")
        self.assertIsNone(org.find("OrganisationID"))
        self.assertIn("Place: Anbar / Heet / Alkasarah", root.findtext(".//Comments"))
        self.assertIn("WRA", text)

    def test_dma_arabic_form_sheet_and_headers(self):
        """The DMA Arabic operator form: own sheet name, Arabic headers, two "number of broadcasts" columns."""
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.title = "completion Report-DMA"
        top = ["الجهة الممولة *", "تاريخ التقرير *", "الموقع الوظيفي لمعد التقرير*", "رقم هوية أمر العمل*",
               "التاريخ الفعلي للبدء*", "التاريخ الفعلي لللإنتهاء*", "النشاط السمعي", None, "النشاط المرئي", None]
        sub = [None] * 6 + ["اسم الوسيلة السمعية", "عدد مرات البث", "اسم الوسيلة المرئية", "عدد مرات البث"]
        row = ["WRA", "30/10/2026", "قائد فريق", "CI-X-EORE-1-26", "06/09/2026", "29/10/2026", "راديو", 3, "تلفاز", 5]
        for i, (t, s, v) in enumerate(zip(top, sub, row), start=1):
            ws.cell(4, i).value, ws.cell(5, i).value, ws.cell(6, i).value = t, s, v
        buf = io.BytesIO()
        wb.save(buf)
        b = self.env["dma.fr.batch"].create({
            "template_id": self.template.id, "office_id": self.office.id,
            "source_file": base64.b64encode(buf.getvalue()), "source_filename": "arabic.xlsx"})
        b.action_check()
        self.assertEqual(b.row_count, 1)

        def raw(name):
            return b.cell_ids.filtered(lambda c: c.field_id.with_context(lang="en_US").name == name).raw

        self.assertEqual(raw("Position"), "قائد فريق")
        self.assertEqual(raw("Task dossier id"), "CI-X-EORE-1-26")
        self.assertEqual(raw("Audio broadcasts"), "3")
        self.assertEqual(raw("Visual broadcasts"), "5")
        self.assertTrue(raw("Actual end date"))

    def test_fix_dialog_without_imsma_data(self):
        """MAC owner missing: the dialog lists RMAC-N/S/C; a wrong MGRS zone: the dialog opens with the fix."""
        b = self.batch
        b.action_check()
        mac = self.cell(7, "MAC owner")
        w = self.env["dma.fr.fix.wizard"].create({"cell_id": mac.id})
        self.assertEqual(w.mode, "list")
        self.assertIn("RMAC-N", w.suggestion_html)
        w.fixed_value = "RMAC-N"
        w.action_apply()
        self.assertNotEqual(self.cell(7, "MAC owner").state, "error")  # typed value: a blue "not checked" note
        mgrs = self.cell(6, "MGRS")
        mgrs.override = "39SKC8778732517"  # zone 39 instead of 38: not valid MGRS
        b.action_check()
        self.assertEqual(mgrs.code, "bad_mgrs")
        self.assertIn("38SKC8778732517", mgrs.suggestion)
        w = self.env["dma.fr.fix.wizard"].create({"cell_id": mgrs.id})
        w._onchange_prefill()
        self.assertEqual(w.new_value, "38SKC8778732517")

    def test_attachment_count_and_accept_do_not_loop(self):
        """The Arabic form gives a number of attachments; an accepted warning stays accepted after other fixes."""
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.title = "completion Report-DMA"
        top = ["الجهة الممولة *", "تاريخ التقرير *", "المرفقات", "MGRS", "التاريخ الفعلي للبدء*", "التاريخ الفعلي لللإنتهاء*"]
        row = ["WRA", "30/10/2026", "8", None, "06/09/2026", "29/10/2026"]
        for i, (t, v) in enumerate(zip(top, row), start=1):
            ws.cell(4, i).value, ws.cell(6, i).value = t, v
        buf = io.BytesIO()
        wb.save(buf)
        att = self.env["ir.attachment"].create({"name": "report.pdf", "datas": base64.b64encode(b"pdf")})
        b = self.env["dma.fr.batch"].create({
            "template_id": self.template.id, "office_id": self.office.id, "attachment_ids": [(6, 0, att.ids)],
            "source_file": base64.b64encode(buf.getvalue()), "source_filename": "arabic.xlsx"})
        b.action_check()

        def cell(name):
            return b.cell_ids.filtered(lambda c: c.field_id.with_context(lang="en_US").name == name)

        # "8" is a count: the one report gets the uploaded file, no "not among the attachments: 8"
        self.assertNotEqual(cell("Attachments").code, "missing_attachment")
        self.assertEqual(b.row_ids.attachment_ids, att)
        # 0 attachments is fine too
        cell("Attachments").override = "0"
        self.assertNotEqual(cell("Attachments").state, "error")
        # no coordinates: a warning; accepted, it stays accepted when another cell is fixed
        no_point = b.cell_ids.filtered(lambda c: c.code == "no_coordinates")
        self.assertEqual(no_point.state, "warning")
        no_point.action_accept()
        cell("Funded by").override = "PMWRA"
        self.assertEqual(no_point.state, "ok")
        self.assertEqual(no_point.code, "no_coordinates")
