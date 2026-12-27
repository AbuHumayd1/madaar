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
    "Biology (confirm applicable edition)": [
        "Cells and diversity of organisms", "Adaptations and classification", "Nutrition and metabolism",
        "Transport, respiration and excretion", "Coordination and reproduction", "Ecology and ecosystems",
        "Health and disease", "Inheritance and variation", "Evolution and continuity of life"],
}


def study_templates():
    return [{"id": f"jamb-{i+1}", "board":"jamb", "subject":source["label"],
             "url":source["url"], "revision":"IBASS reference checked 2026-12-27",
             "scope":"starter_outline", "entries":[{"code":f"T{j+1:02d}", "label":label}
                 for j,label in enumerate(_JAMB_MAPS[source["label"]])]}
            for i,source in enumerate(SOURCES["jamb"]) if source["label"] in _JAMB_MAPS]
