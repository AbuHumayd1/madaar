"""Official reference directory, not a licensed copy of board syllabuses.

Links reviewed 2026-12-28. Availability and editions must be rechecked by staff;
a link is not an endorsement or evidence that a locally entered mapping is complete.
"""
from urllib.parse import urlsplit

from rest_framework.exceptions import ValidationError

from .jamb_topic_index import index_metadata

SOURCES = {
    "jamb": [
        {"label": "JAMB IBASS e-syllabus", "url": "https://ibass.jamb.gov.ng/e-syllabus", "kind": "portal"},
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
        {"label":"Literature in English","url":"https://ibass.jamb.gov.ng/assets/uploads/Literature-in-English.pdf","kind":"subject_reference"},
        {"label":"Physical and Health Education","url":"https://ibass.jamb.gov.ng/assets/uploads/Physical-Health-Education.pdf","kind":"subject_reference"},
        {"label":"Igbo","url":"https://ibass.jamb.gov.ng/assets/uploads/Igbo.pdf","kind":"subject_reference"},
        {"label":"Music","url":"https://ibass.jamb.gov.ng/assets/uploads/Music.pdf","kind":"subject_reference"},
        {"label":"Yoruba","url":"https://ibass.jamb.gov.ng/static/media/Yoruba%20Syllabus%202025%20Reviewed.9a349b29e9f3bae3bb89.pdf","kind":"subject_reference"},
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
    "nbais": [
        {"label": "NBAIS programmes and curriculum guidance", "url": "https://nbais.gov.ng/about", "kind": "guidance"},
        {"label": "NBAIS SAISSCE, Tahfeez and Science streams", "url": "https://www.nbais.com.ng/", "kind": "guidance"},
        {"label": "Obtain authorized NBAIS syllabuses", "url": "https://nbais.gov.ng/contact", "kind": "guidance"},
    ],
}

HOSTS = {
    "jamb": {"jamb.gov.ng", "www.jamb.gov.ng", "ibass.jamb.gov.ng"},
    "waec": {"waecnigeria.org", "www.waecnigeria.org"},
    "neco": {"neco.gov.ng", "www.neco.gov.ng"},
    "nbais": {"nbais.gov.ng", "www.nbais.gov.ng", "nbais.com.ng", "www.nbais.com.ng"},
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


# All 25 subjects listed on the live official IBASS e-syllabus catalogue
# on 2026-12-28. The catalogue uses a PDF viewer; not every PDF exposes a
# separately indexable URL. Link those through the official subject picker.
JAMB_SUBJECTS = (
    ("Agriculture science","Agriculture"), ("Arabic",None), ("Art",None),
    ("Biology","Biology (confirm applicable edition)"), ("Chemistry","Chemistry"),
    ("Christian religious studies",None), ("Commerce",None), ("Computer studies",None),
    ("Economics","Economics"), ("French",None), ("Geography","Geography"),
    ("Government","Government"), ("Hausa",None), ("History",None),
    ("Home-Economics",None), ("Igbo","Igbo"), ("Islamic-Studies","Islamic Religious Studies"),
    ("Literature-In-English","Literature in English"), ("Mathematics","Mathematics"),
    ("Music","Music"), ("Physics","Physics"), ("Physical and Health Education","Physical and Health Education"),
    ("Principles of Accounts",None), ("Use of English","Use of English"), ("Yoruba","Yoruba"),
)


# The official notice and its scanned timetable list numbered papers, not
# objective/written formats. Historical schedule groups are not a current
# syllabus, subject eligibility rule, or a source of assessment defaults.
NBAIS_TIMETABLE = "https://www.nbais.com.ng/june-july-2024-examination-table"
NBAIS_HISTORICAL_GROUPS = (
    ("Arabic Language", "اللغة العربية", ("I", "II", "III")),
    ("Government / Physics", "الحكومة / الفيزياء", ("I", "II")),
    ("Islamic Studies", "الدراسات الإسلامية", ("I", "II", "III")),
    ("Qur'anic Studies", "الدراسات القرآنية", ("I", "II", "III")),
    ("English Language", "اللغة الإنجليزية", ("I", "II")),
    ("Civic Education", "التربية المدنية", ("I", "II")),
    ("Agricultural Science", "العلوم الزراعية", ("I", "II")),
    ("Chemistry", "الكيمياء", ("I", "II")),
    ("Literature in English", "الأدب الإنجليزي", ("I", "II", "III")),
    ("Computer Studies", "علوم الحاسوب", ("I", "II")),
    ("One Nigerian Language", "إحدى اللغات النيجيرية", ("I", "II")),
    ("Mathematics", "الرياضيات", ("I", "II")),
    ("Further Maths / IMGT", "الرياضيات الإضافية / IMGT", ("I", "II")),
    ("Health Education", "التربية الصحية", ("I", "II")),
    ("Economics", "الاقتصاد", ("I", "II")),
    ("Islamic History", "التاريخ الإسلامي", ("I", "II")),
    ("Geography", "الجغرافيا", ("I", "II")),
    ("French", "اللغة الفرنسية", ("I", "II")),
    ("Biology", "الأحياء", ("I", "II")),
)


def nbais_historical_reference():
    return {
        "edition":"June/July 2024",
        "published_on":"2024-06-11",
        "source_url":NBAIS_TIMETABLE,
        "scope":"historical_timetable_only",
        "groups":[{"subject":name,"subject_ar":arabic,"papers":list(papers)}
                  for name,arabic,papers in NBAIS_HISTORICAL_GROUPS],
    }


def is_nbais_historical_reference(board, url):
    # Called after URL validation during creation; tolerate malformed legacy data on read.
    try:
        return board == "nbais" and urlsplit(url).hostname in HOSTS["nbais"] and (
            urlsplit(url).path.rstrip("/").lower() == urlsplit(NBAIS_TIMETABLE).path)
    except (TypeError, ValueError):
        return False


def resource_directory():
    """Public references only. No tenant, learner, or question-bank content."""
    direct = {row["label"]:row["url"] for row in SOURCES["jamb"] if row["kind"]=="subject_reference"}
    catalogue = "https://ibass.jamb.gov.ng/e-syllabus"
    return {
        "jamb": [
            {"id":f"jamb-subject-{index+1}","subject":name,"url":direct.get(label,catalogue),
             "access":"direct_pdf" if label in direct else "subject_picker",
             "catalogue_url":catalogue,"edition_status":"confirm_applicable_edition", **index_metadata(name)}
            for index,(name,label) in enumerate(JAMB_SUBJECTS)
        ],
        "waec": [
            {"id":"waec-access","subject":"WASSCE syllabus access","url":SOURCES["waec"][0]["url"],"access":"registration_guidance"},
            {"id":"waec-subjects","subject":"WASSCE approved subject rules","url":SOURCES["waec"][1]["url"],"access":"registration_guidance"},
            {"id":"waec-texts","subject":"2026–2030 selected reading texts","url":SOURCES["waec"][2]["url"],"access":"reading_list"},
        ],
        "neco": [
            {"id":"neco-access","subject":"SSCE Internal syllabus access","url":SOURCES["neco"][0]["url"],"access":"registration_guidance"},
            {"id":"neco-edition","subject":"2027 SSCE Internal registration guide","url":SOURCES["neco"][1]["url"],"access":"paid_syllabus_guidance"},
        ],
        "nbais": [
            {"id":"nbais-saissce","subject":"SAISSCE","url":SOURCES["nbais"][0]["url"],"access":"programme_guidance","edition_status":"authorized_copy_required"},
            {"id":"nbais-tahfeez","subject":"Tahfeez","url":SOURCES["nbais"][1]["url"],"access":"programme_guidance","edition_status":"authorized_copy_required"},
            {"id":"nbais-science","subject":"Science stream","url":SOURCES["nbais"][1]["url"],"access":"programme_guidance","edition_status":"authorized_copy_required"},
            {"id":"nbais-access","subject":"Syllabus access","url":SOURCES["nbais"][2]["url"],"access":"registration_guidance","edition_status":"authorized_copy_required"},
        ],
        "nbais_historical": nbais_historical_reference(),
        "checked_on":"2026-12-28",
    }
