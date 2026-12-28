"""Official reference directory, not a licensed copy of board syllabuses.

Links verified 2026-12-27. Availability and editions must be rechecked by staff;
a link is not an endorsement or evidence that a locally entered mapping is complete.
"""
from urllib.parse import urlsplit

from rest_framework.exceptions import ValidationError

SOURCES = {
    "jamb": [
        {"label": "JAMB IBASS", "url": "https://ibass.jamb.gov.ng/", "kind": "portal"},
        {"label": "Use of English", "url": "https://ibass.jamb.gov.ng/static/media/Use%20of%20English.d103d53b91e0ef776e71.pdf", "kind": "subject_reference"},
        {"label": "Mathematics", "url": "https://ibass.jamb.gov.ng/static/media/MATHS%20SYLLABUS.e38b5e51e2f2c5eb7b9e.pdf", "kind": "subject_reference"},
        {"label": "Chemistry", "url": "https://ibass.jamb.gov.ng/static/media/new%20chemistry%20syllabus.25c24aa179ca0b233009.pdf", "kind": "subject_reference"},
        {"label": "Physics", "url": "https://ibass.jamb.gov.ng/static/media/Physics%20edited.65b8f641c277efa3d4c8.pdf", "kind": "subject_reference"},
        {"label": "Economics", "url": "https://ibass.jamb.gov.ng/static/media/Economics.56553ef311a8b02d297f.pdf", "kind": "subject_reference"},
        {"label": "Government", "url": "https://ibass.jamb.gov.ng/static/media/Government%20edited.be398a8c7318249b100b.pdf", "kind": "subject_reference"},
        {"label":"Islamic Religious Studies","url":"https://ibass.jamb.gov.ng/static/media/Islamic.973a07ea012af6554ed3.pdf","kind":"subject_reference"},
        {"label":"Geography","url":"https://ibass.jamb.gov.ng/static/media/Geography%20syllabus.8ef3afc8ec815f524e93.pdf","kind":"subject_reference"},
        {"label":"Agriculture","url":"https://ibass.jamb.gov.ng/static/media/AgricPdf.9465f3cd595e9542868a.pdf","kind":"subject_reference"},
        {"label": "Biology (confirm applicable edition)", "url": "https://ibass.jamb.gov.ng/assets/uploads/Biology.pdf", "kind": "subject_reference"},
    ],
    "waec": [
        {"label": "WAEC Nigeria syllabus access guidance", "url": "https://waecnigeria.org/node/30", "kind": "guidance"},
        {"label": "WASSCE entry regulations", "url": "https://www.waecnigeria.org/node/102", "kind": "guidance"},
        {"label": "Selected language and literature texts (2026–2030)", "url": "https://waecnigeria.org/article/list-selected-texts-wassce-arabic-edo-efik-hausa-ibibio-igbo-literature-english-and-0", "kind": "subject_reference"},
    ],
    "neco": [
        {"label": "NECO SSCE Internal syllabus access", "url": "https://neco.gov.ng/exams/ssce-internal", "kind": "guidance"},
        {"label": "2027 SSCE Internal registration guidelines", "url": "https://neco.gov.ng/2027%20SSCE%20INTERNAL%20REGISTRATION%20GUIDELINES.pdf", "kind": "guidance"},
    ],
}

HOSTS = {
    "jamb": {"jamb.gov.ng", "www.jamb.gov.ng", "ibass.jamb.gov.ng"},
    "waec": {"waecnigeria.org", "www.waecnigeria.org"},
    "neco": {"neco.gov.ng", "www.neco.gov.ng"},
}


def validate_official_reference(board, url):
    try:
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or parsed.hostname not in HOSTS.get(board, set()) or
                parsed.username or parsed.password or parsed.port not in (None, 443)):
            raise ValueError()
    except (ValueError, TypeError):
        raise ValidationError({"source_url": "Use an HTTPS reference on the selected examination board's official domain."})
    return url
