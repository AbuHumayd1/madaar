"""PDF-1 extraction tests: no database/session/question creation.

These bounds do not prove protection from parser CPU or peak-memory exhaustion.
No hard timeout/sandbox is implemented by the synchronous extractor.
"""
import hashlib
import io
import logging
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings
from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DictionaryObject, NameObject, TextStringObject, DecodedStreamObject
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from .pdf_extraction import PdfExtractionError, extract_pdf, extract_pdf_bytes


TEXT = '1. A selectable assessment question with sufficient text'


def pdf_bytes(pages=None, image_only=False, size=(595, 842)):
    stream = io.BytesIO()
    canvas = Canvas(stream, pagesize=size)
    for lines in pages if pages is not None else [[TEXT, 'A. First option', 'B. Second option']]:
        if image_only:
            canvas.drawImage(ImageReader(Image.new('RGB', (4, 4), 'white')), 40, 500, width=100, height=100)
        for index, line in enumerate(lines):
            canvas.drawString(40, 780 - index * 20, line)
        canvas.showPage()
    canvas.save()
    return stream.getvalue()


def rewrite(data=None, modify=None):
    writer = PdfWriter()
    if data is not None:
        writer.append(PdfReader(io.BytesIO(data)))
    if modify:
        modify(writer)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def upload(data=None, name='questions.pdf'):
    return SimpleUploadedFile(name, pdf_bytes() if data is None else data, content_type='application/octet-stream')


class PdfExtractionTests(SimpleTestCase):
    def reject(self, code, data=None, **kwargs):
        with self.assertRaises(PdfExtractionError) as caught:
            extract_pdf(upload(data, **kwargs))
        self.assertEqual(caught.exception.code, code)
        self.assertNotIn(TEXT, str(caught.exception))
        return caught.exception

    def test_selectable_text_lines_and_provenance(self):
        data = pdf_bytes()
        result = extract_pdf(upload(data, name='folder/Questions.PDF'))
        self.assertEqual(result['total_pages'], 1)
        page = result['pages'][0]
        self.assertEqual(page['page_number'], 1)
        self.assertIn(TEXT, page['text'])
        self.assertEqual([line['text'] for line in page['lines']], [TEXT, 'A. First option', 'B. Second option'])
        self.assertEqual([line['order'] for line in page['lines']], [1, 2, 3])
        for line in page['lines']:
            self.assertTrue(page['text'][line['start']:].startswith(line['text']))
        self.assertEqual(result['total_extracted_characters'], len(page['text']))
        source = result['source_document']
        self.assertEqual(source['filename'], 'Questions.PDF')
        self.assertEqual(source['file_type'], 'pdf')
        self.assertEqual(source['sha256'], hashlib.sha256(data).hexdigest())
        self.assertEqual(source['extractor'], 'pypdf')
        self.assertEqual(source['extraction_mode'], 'plain')
        self.assertTrue(result['diagnostics'])
        self.assertNotIn('sections', result)

    def test_multiple_pages_preserve_order_and_total(self):
        result = extract_pdf(upload(pdf_bytes([[TEXT + ' page one'], [TEXT + ' page two']])))
        self.assertEqual(result['total_pages'], 2)
        self.assertEqual([p['page_number'] for p in result['pages']], [1, 2])
        self.assertIn('page one', result['pages'][0]['text'])
        self.assertIn('page two', result['pages'][1]['text'])
        self.assertEqual(result['total_extracted_characters'], sum(len(p['text']) for p in result['pages']))

    def test_no_header_footer_hyphenation_or_semantic_cleanup(self):
        result = extract_pdf(upload(pdf_bytes([['Repeated Exam Header', TEXT, 'hyphen-', 'ation', 'Page 1']])))
        text = result['pages'][0]['text']
        for fragment in ['Repeated Exam Header', 'hyphen-', 'ation', 'Page 1']:
            self.assertIn(fragment, text)

    def test_wrong_extension(self):
        self.reject('extension', name='questions.docx')

    def test_fake_pdf_and_signature_are_distinct_from_scans(self):
        self.reject('signature', b'not a PDF')
        self.reject('malformed', b'%PDF-1.7\ninvalid document\n%%EOF')

    def test_corrupt_and_truncated_pdf(self):
        self.reject('malformed', pdf_bytes()[:-30])
        self.reject('malformed', b'%PDF-1.7\n%%EOF')

    def test_encrypted_pdf_including_empty_password(self):
        for password in ['secret', '']:
            data = rewrite(pdf_bytes(), lambda writer: writer.encrypt(user_password=password))
            self.reject('encrypted', data)

    def test_empty_pdf(self):
        self.reject('insufficient_text', rewrite())

    def test_image_only_and_effectively_no_text_pdf(self):
        self.reject('insufficient_text', pdf_bytes([[]], image_only=True))
        self.reject('insufficient_text', pdf_bytes([['Page 1']]))

    def test_mixed_pages_fail_closed_even_when_blank_or_only_numbered(self):
        for unreadable in [[], ['Page 2']]:
            self.reject('mixed_text', pdf_bytes([[TEXT], unreadable]))

    def test_upload_size_checked_before_reading(self):
        with override_settings(PDF_IMPORT_LIMITS={'upload_bytes': 10}):
            self.reject('upload_limit')

    def test_read_is_bounded_even_when_size_is_untrusted(self):
        class Source(io.BytesIO):
            name = 'questions.pdf'
            size = 0
        source = Source(b'%PDF-1.7\n' + b'x' * 40)
        with override_settings(PDF_IMPORT_LIMITS={'upload_bytes': 20}):
            with self.assertRaises(PdfExtractionError) as caught:
                extract_pdf(source)
        self.assertEqual(caught.exception.code, 'upload_limit')
        self.assertEqual(source.tell(), 21)

    def test_page_count_limit(self):
        with override_settings(PDF_IMPORT_LIMITS={'pages': 1}):
            self.reject('page_limit', pdf_bytes([[TEXT], [TEXT]]))

    def test_extracted_text_limit_is_incremental(self):
        data = pdf_bytes([[TEXT], [TEXT], [TEXT]])
        from pypdf._page import PageObject
        original = PageObject.extract_text
        calls = []
        def extract(page, *args, **kwargs):
            calls.append(page)
            return original(page, *args, **kwargs)
        with override_settings(PDF_IMPORT_LIMITS={'text_chars': len(TEXT) + 2}):
            with patch.object(PageObject, 'extract_text', extract):
                self.reject('text_limit', data)
        self.assertEqual(len(calls), 2)

    def test_page_dimensions_limit(self):
        self.reject('page_dimensions', pdf_bytes(size=(20_000, 842)))

    def test_decoded_stream_object_and_depth_limits(self):
        for policy in [{'stream_bytes': 10}, {'decoded_bytes': 10}, {'objects': 1}, {'depth': 1}]:
            with self.subTest(policy=policy), override_settings(PDF_IMPORT_LIMITS=policy):
                self.reject('resource_limit')

    def test_memory_error_is_a_controlled_resource_failure_not_scanned(self):
        with patch('questions.pdf_extraction.PdfReader', side_effect=MemoryError()):
            self.reject('resource_limit')

    def test_javascript_rejected(self):
        self.reject('unsafe_content', rewrite(pdf_bytes(), lambda writer: writer.add_js('app.alert("synthetic");')))

    def test_launch_action_rejected_without_execution(self):
        def add(writer):
            writer._root_object[NameObject('/OpenAction')] = DictionaryObject({
                NameObject('/S'): NameObject('/Launch'), NameObject('/F'): TextStringObject('never-run.exe')})
        self.reject('unsafe_content', rewrite(pdf_bytes(), add))

    def test_embedded_attachment_rejected(self):
        self.reject('unsafe_content', rewrite(pdf_bytes(), lambda writer: writer.add_attachment('synthetic.txt', b'test')))

    def test_external_file_reference_rejected(self):
        def add(writer):
            writer._root_object[NameObject('/TestReference')] = DictionaryObject({
                NameObject('/Type'): NameObject('/Filespec'), NameObject('/F'): TextStringObject('https://example.invalid/test')})
        self.reject('unsafe_content', rewrite(pdf_bytes(), add))

    def test_external_stream_reference_rejected_before_decoding(self):
        def add(writer):
            stream = DecodedStreamObject()
            stream.set_data(b'')
            stream[NameObject('/F')] = TextStringObject('never-read.txt')
            writer._root_object[NameObject('/TestStream')] = writer._add_object(stream)
        self.reject('unsafe_content', rewrite(pdf_bytes(), add))

    def test_failure_messages_and_library_logs_do_not_expose_content(self):
        records = []
        class Capture(logging.Handler):
            def emit(self, record):
                records.append(record.getMessage())
        logger = logging.getLogger('pypdf._reader')
        handler = Capture()
        logger.addHandler(handler)
        try:
            def fail(*args, **kwargs):
                logger.warning(TEXT)
                raise ValueError(TEXT)
            with patch('questions.pdf_extraction.PdfReader', side_effect=fail):
                error = self.reject('malformed')
            self.assertNotIn(TEXT, repr(error))
            self.assertFalse(records)
        finally:
            logger.removeHandler(handler)

    def test_invalid_settings_fail_as_configuration_errors(self):
        with override_settings(PDF_IMPORT_LIMITS={'pages': 0}):
            with self.assertRaisesRegex(ValueError, 'PDF_IMPORT_LIMITS'):
                extract_pdf(upload())

    def test_byte_boundary_has_no_upload_or_model_dependency(self):
        result = extract_pdf_bytes(pdf_bytes())
        self.assertEqual(result['total_pages'], 1)
        self.assertNotIn('filename', result['source_document'])
