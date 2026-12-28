"""Source-linked local topic indexes, not official text or certified mappings."""
from .jamb_topic_index import CATALOGUE_URL, RETRIEVED_ON, index_metadata
from .source_directory import JAMB_SUBJECTS


def study_templates():
    templates = []
    for i, (name, _) in enumerate(JAMB_SUBJECTS, 1):
        data = index_metadata(name)
        templates.append({
            "id": f"jamb-index-{i}", "board": "jamb", "subject": name,
            "url": CATALOGUE_URL, "revision": f"IBASS PDF retrieved {RETRIEVED_ON} · SHA256 {data['pdf_sha256']}",
            "scope": "source_topic_index", "entries": data.pop("topics"), **data,
        })
    return templates
