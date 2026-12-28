"""Original, deliberately broad study maps based on publicly accessible IBASS references.

Never assert the outline is the complete board syllabus. Edition and local mapping
must be confirmed by a human; labels are study categories, not official text.
"""
from .source_directory import SOURCES

_JAMB_MAPS = {
    "Use of English": [
        "Reading and inference", "Passage interpretation and summary", "Vocabulary in context",
        "Grammar and sentence structure", "Written expression and usage", "Speech sounds and stress"],
    "Mathematics": [
        "Number systems and computation", "Algebraic expressions and equations", "Functions and graphs",
        "Geometry and mensuration", "Trigonometric reasoning", "Differentiation and integration", "Data analysis and probability"],
    "Chemistry": [
        "Mixtures and laboratory separation", "Chemical quantities and reactions", "States of matter and gas laws",
        "Atoms and periodic patterns", "Bonding and molecular structure", "Acids, bases and salts",
        "Redox and electrochemistry", "Energy changes, rates and equilibrium", "Metals and nonmetals",
        "Carbon compounds and organic reactions", "Industrial and environmental chemistry"],
    "Physics": [
        "Measurement, units and vectors", "Motion and forces", "Energy, momentum and machines",
        "Gravitation and oscillation", "Properties of matter and fluids", "Thermal physics",
        "Waves and sound", "Light and optical systems", "Electricity and circuits",
        "Magnetism and induction", "Atomic and nuclear physics"],
    "Economics": [
        "Scarcity, choice and allocation", "Economic systems and economic data", "Demand and consumer decisions",
        "Supply and market equilibrium", "Production and costs", "Market structures",
        "Population and employment", "Money, banking and inflation", "National income and public finance",
        "International trade and development", "The Nigerian economy"],
    "Government": [
        "Power, authority and political participation", "Systems and institutions of government",
        "Constitutional principles and citizenship", "Elections and political parties",
        "Public administration and local government", "Political history and constitutional development",
        "Federalism and Nigerian governance", "Foreign policy and international organizations"],
    "Islamic Religious Studies": [
        "Revelation and transmission of the Quran", "Quranic interpretation and recitation", "Hadith preservation and authentication",
        "Selected passages and prophetic teachings", "Arabian society before Islam", "Prophetic biography and early Muslim communities",
        "Caliphate and Islamic civilization", "Islam in West Africa", "Faith and theological principles",
        "Worship and its practical rulings", "Ethics and social obligations", "Family, economic and civic relations"],
    "Geography": [
        "Mapping and spatial measurements", "Landforms and earth processes", "Weather and climate systems",
        "Water, soils and natural vegetation", "Population distribution and mobility", "Rural and urban settlement",
        "Economic activities and development", "Transport and global exchange", "Nigeria's regions and resources",
        "Environmental stewardship and West African cooperation"],
    "Agriculture": [
        "Agricultural systems and economic contribution", "Environmental factors and soils",
        "Soil fertility and conservation", "Crop production and protection", "Plant improvement and propagation",
        "Animal husbandry and nutrition", "Animal health and improvement", "Farm tools and mechanization",
        "Agricultural planning, finance and marketing", "Extension and rural development"],
    "Literature in English": [
        "Reading drama and theatrical conventions", "Interpreting poetry and sound devices",
        "Narrative perspective and prose analysis", "Character, plot and setting",
        "Theme, imagery and language use", "Critical response and prescribed reading (confirm edition)"],
    "Physical and Health Education": [
        "Physical activity and fitness", "Human movement and the body", "Fundamental sports skills and rules",
        "Health habits and disease prevention", "Safety, injury prevention and first aid",
        "Nutrition and community wellbeing", "Recreation and sport administration"],
    "Igbo": [
        "Composition and passage understanding", "Pronunciation, tone and spelling",
        "Language varieties and standard forms", "Word formation and sentence structure",
        "Translation and figurative language", "Spoken and written literary genres",
        "Cultural practices and values"],
    "Music": [
        "Notation, rhythm and pitch concepts", "Scales, keys and tonal relationships",
        "Harmony and musical form", "Listening and musical analysis",
        "African musical traditions", "Western musical periods and styles", "Musicians and society"],
    "Yoruba": [
        "Understanding prose and verse", "Composition and communication", "Speech sounds and tone",
        "Word formation and grammatical patterns", "Spelling and translation",
        "Oral and written literary traditions", "Yoruba cultural practices"],
    "Biology (confirm applicable edition)": [
        "Cells and diversity of organisms", "Adaptations and classification", "Nutrition and metabolism",
        "Transport, respiration and excretion", "Coordination and reproduction", "Ecology and ecosystems",
        "Health and disease", "Inheritance and variation", "Evolution and continuity of life"],
}


def study_templates():
    return [{"id": f"jamb-{i+1}", "board":"jamb", "subject":source["label"],
             "url":source["url"], "revision":"IBASS reference checked 2026-12-28",
             "scope":"starter_outline", "entries":[{"code":f"T{j+1:02d}", "label":label}
                 for j,label in enumerate(_JAMB_MAPS[source["label"]])]}
            for i,source in enumerate(SOURCES["jamb"]) if source["label"] in _JAMB_MAPS]
