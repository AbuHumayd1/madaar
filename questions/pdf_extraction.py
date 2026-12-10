"""PDF-1: bounded text extraction only; no models, sessions, OCR or semantics.

Synchronous limits are NOT a sandbox. PdfReader, decompression and extract_text
can allocate memory before our post-decode/text checks or run for a long time.
The byte-to-pages boundary is deliberately separate for future resource-limited
execution. Do not expose this foundation to public uploads without assessing
production isolation. No portable hard memory/CPU limit is claimed here.
"""
import hashlib
import io
import logging
import math
import re
from contextlib import contextmanager
from contextvars import ContextVar

from django.conf import settings
from pypdf import PdfReader, __version__ as PYPDF_VERSION
from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject, StreamObject


DEFAULT_LIMITS = {
    'upload_bytes': 10 * 1024 * 1024,
    'pages': 100,
    'text_chars': 1_000_000,
    'page_points': 14_400,
    'page_area': 20_000_000,
    'stream_bytes': 8 * 1024 * 1024,
    'decoded_bytes': 32 * 1024 * 1024,
    'objects': 20_000,
    'depth': 64,
    'meaningful_chars_per_page': 20,
}
MESSAGES = {
    'extension': 'Choose a PDF file.',
    'signature': 'This file is not a supported PDF.',
    'malformed': 'This PDF is malformed or incomplete. Export a new PDF and try again.',
    'encrypted': 'Encrypted or password-protected PDFs are not supported.',
    'unsafe_content': 'This PDF contains unsupported actions, attachments or external file references.',
    'upload_limit': 'This PDF exceeds the upload-size limit.',
    'page_limit': 'This PDF exceeds the page-count limit.',
    'text_limit': 'This PDF exceeds the extracted-text limit.',
    'page_dimensions': 'This PDF contains unsupported page dimensions.',
    'resource_limit': 'This PDF exceeds the extraction resource limits.',
    'insufficient_text': 'This PDF has insufficient extractable text. It may contain scanned pages. Scanned-document import is not supported yet.',
    'mixed_text': 'Some PDF pages have insufficient extractable text. Import is stopped to avoid omitting content. Scanned-document import is not supported yet.',
}


class PdfExtractionError(ValueError):
    """Only stable codes/static messages; never attach the source exception."""
    def __init__(self, code):
        self.code = code
        super().__init__(MESSAGES[code])


def limits():
    configured = getattr(settings, 'PDF_IMPORT_LIMITS', {})
    result = {**DEFAULT_LIMITS, **configured}
    if set(configured) - set(DEFAULT_LIMITS) or any(type(v) is not int or v <= 0 for v in result.values()):
        raise ValueError('PDF_IMPORT_LIMITS requires supported positive integer limits.')
    return result


_extracting = ContextVar('pdf_extraction_private', default=False)


class _PrivateLibraryLogs(logging.Filter):
    def filter(self, record):
        return not _extracting.get()


_private_logs = _PrivateLibraryLogs()


@contextmanager
def _quiet_library():
    # Context-local suppression avoids logging parser diagnostics containing input
    # bytes. Other requests retain normal logging; filters stay installed safely.
    for name in list(logging.Logger.manager.loggerDict):
        if name == 'pypdf' or name.startswith('pypdf.'):
            logger = logging.getLogger(name)
            if _private_logs not in logger.filters:
                logger.addFilter(_private_logs)
    token = _extracting.set(True)
    try:
        yield
    finally:
        _extracting.reset(token)


def _inspect_graph(reader, lim):
    """Inspect reachable objects, not a comprehensive PDF malware scanner.

    Does not execute actions or resolve network/file destinations. Decoded-stream
    checks happen before text extraction, but decoding itself is not hard-bounded.
    """
    pending = [(reader.trailer, 0)]
    seen = set()
    count = decoded = 0
    blocked_keys = {'/JS', '/JavaScript', '/EmbeddedFiles', '/EF', '/AA', '/OpenAction', '/A', '/XFA'}
    blocked_types = {'/Filespec', '/EmbeddedFile', '/RichMedia', '/3D'}
    while pending:
        obj, depth = pending.pop()
        if depth > lim['depth']:
            raise PdfExtractionError('resource_limit')
        if isinstance(obj, IndirectObject):
            identity = ('ref', obj.idnum, obj.generation)
            if identity in seen:
                continue
            seen.add(identity)
            obj = obj.get_object()
        else:
            identity = ('object', id(obj))
            if identity in seen:
                continue
            seen.add(identity)
        count += 1
        if count > lim['objects']:
            raise PdfExtractionError('resource_limit')
        if isinstance(obj, DictionaryObject):
            if blocked_keys.intersection(obj.keys()) or ('/Type' in obj and obj['/Type'] in blocked_types) or ('/Subtype' in obj and obj['/Subtype'] in blocked_types):
                raise PdfExtractionError('unsafe_content')
            if ('/S' in obj and obj['/S']) in {'/JavaScript', '/Launch', '/GoToR', '/GoToE', '/URI', '/SubmitForm', '/ImportData', '/Rendition'}:
                raise PdfExtractionError('unsafe_content')
            if isinstance(obj, StreamObject):
                if '/F' in obj:
                    raise PdfExtractionError('unsafe_content')
                # Image pixels are not decoded here. Non-image streams include
                # page/form streams that extract_text can otherwise inflate later.
                if ('/Subtype' not in obj or obj['/Subtype'] != '/Image'):
                    data = obj.get_data()
                    decoded += len(data)
                    if len(data) > lim['stream_bytes'] or decoded > lim['decoded_bytes']:
                        raise PdfExtractionError('resource_limit')
            if len(pending) + len(obj) > lim['objects']:
                raise PdfExtractionError('resource_limit')
            pending.extend((value, depth + 1) for value in obj.values())
        elif isinstance(obj, ArrayObject):
            if len(pending) + len(obj) > lim['objects']:
                raise PdfExtractionError('resource_limit')
            pending.extend((value, depth + 1) for value in obj)


def extract_pdf_bytes(data, *, policy=None):
    """Worker-ready byte-to-page boundary. Plain extraction retains source order;
    layout mode would manufacture spacing without providing semantic certainty.
    Lines/offsets describe extracted text, not guaranteed visual PDF coordinates.
    Every page must have meaningful text: even blank pages block partial import.
    """
    lim = policy if policy is not None else limits()
    if len(data) > lim['upload_bytes']:
        raise PdfExtractionError('upload_limit')
    if not re.match(br'%PDF-(?:1\.[0-7]|2\.0)(?:\r|\n|\s)', data[:16]):
        raise PdfExtractionError('signature')
    if not data.rstrip().endswith(b'%%EOF'):
        raise PdfExtractionError('malformed')
    try:
        with _quiet_library():
            reader = PdfReader(io.BytesIO(data), strict=True)
            if reader.is_encrypted:
                raise PdfExtractionError('encrypted')
            page_count = len(reader.pages)
            if page_count > lim['pages']:
                raise PdfExtractionError('page_limit')
            if not page_count:
                raise PdfExtractionError('insufficient_text')
            # Check geometry before any content-stream decoding.
            dimensions = []
            for page in reader.pages:
                width, height = float(page.mediabox.width), float(page.mediabox.height)
                scale = float(page['/UserUnit']) if '/UserUnit' in page else 1.0
                width, height = width * scale, height * scale
                if not all(math.isfinite(v) and v > 0 for v in (width, height, scale)) or max(width, height) > lim['page_points'] or width * height > lim['page_area']:
                    raise PdfExtractionError('page_dimensions')
                dimensions.append((width, height))
            _inspect_graph(reader, lim)
            pages = []
            total = 0
            readable = []
            for number, page in enumerate(reader.pages, 1):
                width, height = dimensions[number - 1]
                text = page.extract_text(extraction_mode='plain') or ''
                # Check each page immediately, before retaining it or making lines.
                total += len(text)
                if total > lim['text_chars']:
                    raise PdfExtractionError('text_limit')
                readable.append(sum(c.isalnum() for c in text) >= lim['meaningful_chars_per_page'])
                offset = 0
                lines = []
                for order, line in enumerate(text.splitlines(keepends=True), 1):
                    lines.append({'order': order, 'start': offset, 'text': line.rstrip('\r\n')})
                    offset += len(line)
                pages.append({'page_number': number, 'text': text, 'lines': lines,
                              'width_points': width, 'height_points': height})
            if not any(readable):
                raise PdfExtractionError('insufficient_text')
            if not all(readable):
                raise PdfExtractionError('mixed_text')
            return {'pages': pages, 'total_pages': page_count, 'total_extracted_characters': total,
                    'source_document': {'file_type': 'pdf', 'sha256': hashlib.sha256(data).hexdigest(),
                                        'extractor': 'pypdf', 'extractor_version': PYPDF_VERSION,
                                        'extraction_mode': 'plain'},
                    'diagnostics': [{'code': 'inferred_line_boundaries',
                                     'message': 'PDF line boundaries are inferred; source layout requires semantic validation.'}]}
    except PdfExtractionError:
        raise
    except (MemoryError, RecursionError):
        raise PdfExtractionError('resource_limit') from None
    except Exception:
        # pypdf errors can contain source bytes. Do not chain/log their messages.
        raise PdfExtractionError('malformed') from None


def extract_pdf(upload):
    """Bounded upload adapter; no persistence or database access."""
    name = getattr(upload, 'name', '')
    if not isinstance(name, str) or not name.lower().endswith('.pdf'):
        raise PdfExtractionError('extension')
    lim = limits()
    if getattr(upload, 'size', 0) > lim['upload_bytes']:
        raise PdfExtractionError('upload_limit')
    try:
        data = upload.read(lim['upload_bytes'] + 1)
    except (OSError, ValueError):
        raise PdfExtractionError('malformed') from None
    result = extract_pdf_bytes(data, policy=lim)
    result['source_document']['filename'] = name.replace('\\', '/').rsplit('/', 1)[-1][:255]
    return result
