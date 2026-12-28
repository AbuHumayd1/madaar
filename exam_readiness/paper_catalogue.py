"""Factual paper timings only, from the official Nigeria school timetables.

WAEC final March 2026; NECO proposed 2027. Neither timetable specifies
question counts or answer-option counts. Never infer those from time.
"""
# key, subject, accepted local names, objective minutes, other components
WAEC_OBJECTIVE = [
    ("biology","Biology","biology",50,[("Essay",100),("Practical",120)]),
    ("chemistry","Chemistry","chemistry",60,[("Essay",120),("Practical",120)]),
    ("physics","Physics","physics",75,[("Essay",90),("Practical",165)]),
    ("economics","Economics","economics",60,[("Essay",120)]),
    ("government","Government","government",60,[("Essay",120)]),
    ("islamic","Islamic Studies","islamic studies|islamic religious studies|irs",50,[("Essay",120)]),
    ("christian","Christian Religious Studies","christian religious studies|crs|christian studies",60,[("Essay",120)]),
    ("civic","Civic Education","civic education",60,[("Essay",120)]),
    ("agriculture","Agriculture","agriculture|agricultural science|agric science",50,[("Essay",130),("Practical",90)]),
    ("geography","Geography","geography",60,[("Essay",120),("Practical and physical geography",110)]),
    ("history","Nigerian History","nigerian history|history",60,[("Essay",120)]),
    ("literature","Literature in English","literature in english|literature-in-english|literature",60,[("Prose",75),("Drama and poetry",150)]),
    ("accounting","Accounting","accounting|financial accounting|accounts",60,[("Essay",150)]),
    ("commerce","Commerce","commerce",50,[("Essay",120)]),
    ("marketing","Marketing","marketing",50,[("Essay",120)]),
    ("arabic","Arabic","arabic|arabic language",50,[("Essay",120),("Oral",15)]),
    ("french","French","french|french language",60,[("Essay",75),("Oral",40)]),
    ("hausa","Hausa","hausa",60,[("Essay",120)]),
    ("igbo","Igbo","igbo",60,[("Essay",120)]),
    ("yoruba","Yoruba","yoruba|yorùbá",60,[("Essay",120)]),
    ("further-maths","Further Mathematics","further mathematics|further maths|mathematics elective",90,[("Essay",150)]),
    ("physical-ed","Physical Education","physical education|pe",50,[("Essay",80),("Performance",120)]),
    ("health-ed","Health Education","health education|health science",60,[("Essay",90),("Alternative practical",105)]),
    ("foods","Foods and Nutrition","foods and nutrition|food and nutrition|foods & nutrition",60,[("Essay",75),("Practical planning",60),("Practical",180)]),
    ("home-management","Home Management","home management",60,[("Essay",60),("Practical planning",60),("Practical",180)]),
    ("technical-drawing","Technical Drawing","technical drawing",60,[("Essay",105),("Drawing",165)]),
    ("visual-art","Visual Art","visual art|visual arts|fine art",50,[("Essay",120),("Drawing",180),("Creative design",180),("Project",None)]),
    ("music","Music","music",60,[("Essay",120),("Aural",45),("Performance",30)]),
    ("catering","Catering Craft","catering craft",40,[("Essay",50),("Alternative practical",40)]),
    ("fashion","Fashion Design and Garment Making","fashion design and garment making|fashion design & garment making",40,[("Essay",45),("Alternative practical",40)]),
    ("livestock","Livestock Farming","livestock farming",40,[("Essay",120),("Practical",90)]),
    ("computer-hardware","Computer Hardware and GSM Repairs","computer hardware and gsm repairs",45,[("Essay",95)]),
    ("solar","Solar Photovoltaic Installation and Maintenance","solar photovoltaic installation and maintenance",45,[("Essay",135)]),
    ("beauty","Beauty and Cosmetology","beauty and cosmetology|beauty & cosmetology",40,[("Essay",80),("Alternative practical",60)]),
]
# NECO publishes these as combined sittings. Only combined time is known.
# Keep component names and separately scheduled papers, not invented splits.
NECO_COMBINED = [
    ("chemistry","Chemistry",180,[("Practical",120)]),
    ("physics","Physics",180,[("Practical",165)]),
    ("biology","Biology",150,[("Practical",120)]),
    ("economics","Economics",180,[]),
    ("government","Government",160,[]),
    ("islamic","Islamic Studies",150,[]),
    ("christian","Christian Religious Studies",150,[]),
    ("civic","Civic Education",180,[]),
    ("agriculture","Agricultural Science",150,[("Practical",90)]),
    ("commerce","Commerce",160,[]),
    ("accounting","Accounting",230,[]),
    ("marketing","Marketing",160,[]),
    ("arabic","Arabic",195,[("Oral",80)]),
    ("hausa","Hausa",180,[]),
    ("igbo","Igbo",180,[]),
    ("yoruba","Yoruba",180,[]),
    ("history","Nigerian History",180,[]),
    ("computer","Computer Studies",180,[("Practical",180)]),
    ("music","Music",150,[("Performance",90),("Aural",50)]),
    ("foods","Foods and Nutrition",150,[("Practical",180)]),
    ("home-management","Home Management",150,[("Practical",180)]),
    ("physical-ed","Physical Education",120,[("Practical",None)]),
    ("health-ed","Health Education",120,[("Practical",90)]),
    ("visual-art","Visual Art",180,[("Drawing",180),("Creative design",180)]),
    ("catering","Catering Craft",150,[("Practical",180)]),
    ("fashion","Fashion Design and Garment Making",150,[("Practical",240)]),
    ("livestock","Livestock Farming",90,[("Practical",90),("Progressive assessments",None)]),
    ("computer-hardware","Computer Hardware and GSM Repairs",180,[("Practical",180)]),
    ("beauty","Beauty and Cosmetology",150,[("Practical",180)]),
]

def components(rows):
    return [{"label":label,"minutes":minutes} for label,minutes in rows]

def objective_references(waec, neco):
    refs = {
        "waec-"+key: {"board":"waec","edition":"2026 WASSCE (school, Nigeria)",
            "label":name+" · objective","questions":None,"minutes":minutes,"options":None,
            "source":waec,"subject_kind":aliases,"other_components":components(other)}
        for key,name,aliases,minutes,other in WAEC_OBJECTIVE
    }
    refs["neco-further-maths"] = {"board":"neco","edition":"2027 SSCE Internal (proposed)",
        "label":"Further Mathematics · objective","questions":None,"minutes":120,"options":None,
        "source":neco,"subject_kind":"further mathematics|further maths","other_components":components([("Essay",150)])}
    return refs

def session_references(neco):
    rows = [{"id":"neco-session-"+key,"board":"neco","edition":"2027 SSCE Internal (proposed)",
            "subject":name,"session":"Objective and written papers (combined)","minutes":minutes,
            "questions":None,"objective_minutes":None,"other_components":components(other),"source":neco}
            for key,name,minutes,other in NECO_COMBINED]
    rows.extend([
        {"id":"neco-session-geography","board":"neco","edition":"2027 SSCE Internal (proposed)","subject":"Geography","session":"Objective and practical/physical geography","minutes":150,"questions":None,"objective_minutes":None,"other_components":components([("Human and regional geography essay",120)]),"source":neco},
        {"id":"neco-session-literature","board":"neco","edition":"2027 SSCE Internal (proposed)","subject":"Literature in English","session":"Objective and prose","minutes":135,"questions":None,"objective_minutes":None,"other_components":components([("Drama and poetry",100)]),"source":neco},
        {"id":"neco-session-technical-drawing","board":"neco","edition":"2027 SSCE Internal (proposed)","subject":"Technical Drawing","session":"Objective and drawing","minutes":150,"questions":None,"objective_minutes":None,"other_components":components([("Practical",180)]),"source":neco},
        {"id":"neco-session-french","board":"neco","edition":"2027 SSCE Internal (proposed)","subject":"French","session":"Written comprehension","minutes":60,"questions":None,"objective_minutes":None,"other_components":components([("Written expression",105),("Oral",60)]),"source":neco},
    ])
    return rows
