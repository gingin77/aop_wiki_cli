"""Keyword rules for the organ-system / toxicity-type domain analysis.

Two axes are classified, and an AOP or Key Event may carry several labels on each:

* ``ORGAN_SYSTEM_RULES``  -- which organ system the record is about.
* ``TOXICITY_TYPE_RULES`` -- cross-cutting kinds of toxicity that are not tied
  to one organ (carcinogenicity, genotoxicity, developmental toxicity, acute
  toxicity / lethality, ...).

Every organ system also implies an organ-directed toxicity type through
``ORGAN_SYSTEM_TO_TOXICITY_TYPE`` (liver -> hepatotoxicity, nervous system ->
neurotoxicity, ...), so the toxicity-type axis is the union of both.

Each rule is a regular expression fragment, matched case-insensitively. A
fragment only matches at the start of a word (``hepat`` matches "hepatocyte"
but ``renal`` does not match "adrenal"); it may end mid-word, so stems are
allowed. Add ``\\b`` at the end of a fragment to require a whole word. Prefix a
fragment with ``cs:`` to match case-sensitively (for acronyms such as ``cs:TSH``).
"""

ORGAN_SYSTEM_RULES = {
    "Liver / hepatobiliary": [
        r"hepat", r"liver", r"steatosis", r"steatohepatitis", r"cholesta", r"bile\b",
        r"biliary", r"kupffer", r"stellate cell", r"cirrho", r"cholangio", r"cs:BSEP",
        r"cs:NAFLD", r"cs:NASH", r"cs:MASLD", r"sinusoid", r"gallbladder", r"cs:DILI",
        r"kup+f+er", r"mallory", r"glucuronyltransferase",
    ],
    "Nervous system": [
        r"neur", r"brain", r"nerv", r"synap", r"axon", r"myelin", r"dendrit(?!ic cell)",
        r"glia", r"astrocyt", r"microglia", r"oligodendro", r"cogniti", r"learning",
        r"memory", r"seizure", r"epilep", r"convuls", r"dopamin", r"cs:GABA", r"gaba\b",
        r"glutamatergic", r"glutamate (receptor|dyshomeostasis|release|uptake)",
        r"cs:NMDA", r"cs:AMPA\b", r"kainate", r"ionotropic", r"acetylcholin",
        r"cs:AChE\b", r"cholinerg", r"cholinesterase", r"nicotinic", r"cs:nAChR",
        r"muscarinic", r"serotonin", r"5-HT", r"5-hydroxytryptamine", r"hippocamp",
        r"cerebr", r"cerebell", r"neocort", r"prefrontal", r"cortical (neuron|layer|develop)",
        r"hypothalam", r"spinal", r"locomot", r"motor (function|activity|deficit|coordination|impair)",
        r"behavio", r"parkinson", r"alzheimer", r"dementia", r"encephal", r"autis",
        r"anxiety", r"depression\b(?! of)", r"schizophren", r"intellectual", r"cs:IQ\b",
        r"mental retard", r"tau\b", r"amyloid", r"synuclein", r"striat", r"nigra",
        r"blood[- ]brain barrier", r"action potential", r"excitotox", r"excitab",
        r"sodium channel", r"voltage-gated", r"paralysis", r"ataxia", r"tremor",
        r"narcosis", r"cs:BDNF", r"cs:DNT\b", r"hyperactiv", r"foraging", r"sleep",
        r"psychomotor", r"mood", r"olfactory bulb", r"opioid", r"cannabinoid",
        r"ryanodine", r"adrenergic", r"norepinephrine", r"noradren", r"histaminergic",
        r"glycine receptor", r"chloride channel", r"ion channel",
        r"sedation", r"analgesia", r"agitation", r"reward", r"anti-?depress", r"coordination",
        r"microcephal", r"heterotopia", r"(hypo|de|re)myelin", r"cortical (thickness|architecture)",
        r"cs:TDP-43", r"tyrosine hydroxylase", r"membrane depolari[sz]ation", r"dopa\b",
    ],
    "Immune system": [
        r"immun", r"lymph", r"T[- ]cell", r"B[- ]cell", r"T[- ]lymph", r"dendritic cell",
        r"macrophag", r"neutrophil", r"eosinophil", r"mast cell", r"leu[ck]ocyt",
        r"monocyt", r"cytokine", r"interleukin", r"cs:IL-?\d", r"cs:TNF", r"interferon",
        r"cs:IFN", r"antibod", r"cs:IgE\b", r"cs:Ig[GMA]\b", r"allerg", r"sensiti[sz]ation",
        r"hypersensitiv", r"autoimmun", r"thymus", r"thymic", r"thymocyt", r"spleen",
        r"splen", r"complement (activ|system)", r"cs:TLR", r"toll[- ]like", r"inflammasome",
        r"cs:NLRP3", r"cs:Th(1|2|17)\b", r"T[- ]helper", r"cs:Treg", r"antigen", r"cs:MHC\b",
        r"chemokine", r"anaphyla", r"calcineurin", r"cs:JAK\d", r"cs:NFAT", r"infection",
        r"host resistance", r"inflamm", r"cs:TDAR", r"phagocyt", r"natural killer",
        r"cs:NK cell", r"cs:COVID", r"cs:SARS", r"viral", r"sepsis", r"cs:STING",
        r"histamine release", r"hapten", r"covalent binding,? (to )?protein",
        r"cs:NF-?[kκ]B", r"nuclear factor kappa", r"cs:MyD88", r"damage-associated molecular pattern",
        r"vaccin", r"lupus", r"disease susceptibility", r"cs:IKK", r"cs:IKB",
    ],
    "Kidney / urinary system": [
        r"kidney", r"renal", r"nephr", r"glomerul", r"proximal tubul", r"tubular (necrosis|injury|damage|cell|epitheli|dysfunction)",
        r"urothel", r"urin", r"(?<!swim )(?<!gall )(?<!gas )bladder", r"podocyt", r"uric", r"albuminuria",
        r"proteinuria", r"fanconi", r"ureter", r"hyperuric",
        r"creatinine", r"osmoregulat",
    ],
    "Cardiovascular system": [
        r"cardi(?!olipin)", r"myocard", r"heart", r"vascul", r"cardiovascul", r"cerebrovascul",
        r"endotheli", r"arter", r"athero", r"hypertens", r"hypotens", r"blood pressure",
        r"vasoconstr", r"vasodilat", r"vasorelax", r"angiogen", r"cs:hERG", r"cs:ERG\b",
        r"ether-a-go-go", r"cs:QT\b", r"arrhythm", r"torsade", r"aort", r"ventric",
        r"atrial", r"blood vessel", r"stroke", r"isch(a)?em", r"infarct", r"cs:VEGF",
        r"vasculogenesis", r"circulatory", r"smooth muscle", r"plaque", r"pericyt",
        r"bradycard", r"tachycard", r"cardiomyo",
        r"(after|re)depolari[sz]ation", r"repolari[sz]ation", r"pacemaker", r"cs:SA node", r"funny current",
        r"cs:HCN\b", r"troponin", r"sarcomere", r"(hemo)?pericard", r"angiotensin", r"cs:ACE2?\b",
        r"cs:AT1R", r"cs:Ang\b", r"potassium current", r"microcirculation", r"blood viscosity",
        r"foam cell", r"cs:ANG/Tie2", r"angiopoietin", r"plasma volume",
    ],
    "Respiratory system": [
        r"lung", r"pulmon", r"respiratory (?!chain)", r"respiration organ", r"airway",
        r"bronch", r"alveol", r"surfactant", r"asthma", r"cs:COPD", r"emphysema", r"pneumo",
        r"trache", r"nasal", r"nose", r"gill", r"mucocilia", r"cilia(ry)? beat", r"cs:CFTR",
        r"pleura", r"mesotheli", r"cs:ARDS", r"larynx", r"laryng", r"breath", r"apnea",
        r"hypoxemia", r"clara cell", r"club cell", r"mucus", r"mucin", r"goblet cell",
        r"airway surface liquid", r"cs:ASL\b", r"cs:FEV",
        r"tidal volume", r"cilia movement", r"cyanosis",
    ],
    "Reproductive system": [
        r"reproduc", r"fertil", r"fecund", r"testi", r"sperm", r"ovar", r"oocyt", r"oogen",
        r"oogoni", r"ovulat", r"(?<!thyroid )follic(?!ular (cell )?(adenoma|carcinoma|tumor))",
        r"uter(us|ine)", r"endometri", r"vagin", r"prostat(e|ic)", r"epididym",
        r"seminal", r"seminiferous", r"leydig", r"sertoli", r"granulosa", r"theca",
        r"gonad(?!otrop)", r"germ cell", r"gamet", r"spawn", r"egg", r"estrous", r"estrus",
        r"oestrous", r"menstr", r"pregnan", r"placent", r"trophoblast", r"preeclampsia",
        r"lactation", r"mammary", r"breast", r"anogenital", r"cs:AGD\b", r"nipple",
        r"hypospadia", r"cryptorchid", r"penis", r"penile", r"genital", r"mating",
        r"puberty", r"implantation", r"decidual", r"vitellogen", r"cs:VTG\b", r"luteal",
        r"corpus luteum", r"oviduct", r"erectile", r"zona pellucida", r"meio", r"prepuce",
        r"preputial", r"perine", r"cumulus", r"sex (ratio|reversal|differentiation|determination)",
        r"masculini[sz]", r"feminini?[sz]", r"intersex", r"wolffian", r"m(u|ü)llerian",
        r"gubernacul", r"parturition", r"dystocia", r"leiomyoma", r"offspring (number|production)",
        r"urethra", r"oviposition", r"ectoplasmic speciali[sz]ation",
    ],
    "Endocrine system": [
        r"thyro", r"cs:T4\b", r"cs:T3\b", r"cs:TSH\b", r"cs:TPO\b", r"cs:NIS\b",
        r"deiodinase", r"iodide", r"iodine", r"cs:TTR\b", r"transthyretin", r"cs:TH\b",
        r"cs:THs\b", r"cs:TR\b", r"estrogen", r"oestrogen", r"estradiol", r"oestradiol",
        r"cs:(?<!rostaglandin )E2\b", r"androgen", r"testosterone", r"dihydrotestosterone", r"cs:DHT\b",
        r"aromatase", r"steroid", r"glucocortic", r"mineralocortic", r"cortisol",
        r"corticoster", r"progest", r"hormon", r"endocrin", r"pituitar", r"hypothalam",
        r"cs:GnRH", r"cs:LH\b", r"cs:FSH\b", r"gonadotrop", r"gonadtroph", r"adrenal",
        r"prolactin", r"estrogen receptor", r"cs:ER(α|β|alpha|beta)", r"cs:ER\b(?! stress)(?!-stress)",
        r"cs:AR\b(?! at)", r"cs:GR\b", r"cs:CYP19", r"cs:CYP17", r"cs:CYP11", r"cs:StAR\b",
        r"5(α|alpha|a)?-reductase", r"kisspeptin", r"cs:HP[GTA]\b", r"ecdys", r"juvenile hormone",
        r"methyl farnesoate", r"vitellogen", r"cs:VTG\b", r"melatonin", r"oxytocin",
        r"cs:INSL3", r"cs:11β", r"cs:17β", r"cs:17beta", r"cs:3β", r"cholesterol side[- ]chain",
        r"parathyroid", r"vitamin D", r"leydig", r"luteini[sz]ing", r"retinoid X receptor",
        r"androst", r"dehydroepiandrosterone", r"cortisone", r"hydroxyecdys", r"cs:IGF",
    ],
    "Gastrointestinal system": [
        r"intestin", r"gut\b", r"gastr", r"stomach", r"forestomach", r"colon\b", r"colorectal",
        r"colitis", r"duoden", r"enterocyt", r"enter(itis|opathy)", r"bowel", r"diarr",
        r"microbio", r"dysbiosis", r"(o)?esophag", r"oral cavity", r"pancrea(?!tic (beta|β|islet))",
        r"acinar", r"emesis", r"vomit", r"villi", r"villous", r"crypt\b", r"crypt cell",
        r"tight junction", r"salivary", r"digest",
        r"mucosa", r"mucous", r"cs:CCK\b", r"trypsin", r"ileal", r"ileum", r"bicarbonate",
    ],
    "Skin": [
        r"skin", r"derm", r"epiderm", r"keratinocyt", r"cutaneous", r"melan(in|ocyt|oma)",
        r"hair (loss|follicle)", r"sebaceous", r"chloracne", r"blister",
        r"pigment", r"melanosome", r"tyrosinase",
    ],
    "Sensory organs (eye, ear, olfaction)": [
        r"eye", r"ocular", r"ophthalm", r"retina\b", r"retinal (cell|pigment|layer|degenerat|ganglion|vascul|develop|structure)",
        r"photorecept", r"cornea", r"lens\b", r"vision", r"visual", r"blind", r"cataract",
        r"optic", r"\bear\b", r"hearing", r"cochlea", r"hair cell", r"\botic", r"ototox",
        r"otolith", r"auditory", r"olfact", r"lateral line", r"anosmia", r"smell",
        r"sustentacular", r"vestibul",
        r"dysgeusia", r"taste",
    ],
    "Musculoskeletal system": [
        r"(?<!smooth )(?<!cardiac )muscle", r"muscul", r"skelet", r"bone(?! marrow)", r"osteo",
        r"cartilag", r"chondro", r"craniofacial", r"limb", r"\bfin\b", r"myopath", r"myofib(er|re)",
        r"rhabdomyo", r"sarcopeni", r"notochord", r"vertebra", r"tendon", r"somite",
        r"myogen", r"myotub", r"myoblast", r"skull", r"digit\b", r"joint", r"arthrit",
        r"(?<!dendritic )spine\b", r"scoliosis", r"cleft palate", r"palat", r"facial",
    ],
    "Blood / hematopoietic system": [
        r"h(a)?emato", r"h(a)?emoglobin", r"h(a)?emoly", r"h(a)?emorrhag", r"h(a)?emosta",
        r"erythro", r"an(a)?emi", r"platelet", r"coagul", r"thromb", r"bone marrow",
        r"leuk(a)?emi", r"clotting", r"fibrin", r"vitamin K", r"red blood cell",
        r"h(a)?eme\b", r"porphyr", r"h(a)?ematopoie", r"bleeding", r"cs:RBC",
        r"oxygen[- ]carrying", r"cytopenia", r"neutropenia",
        r"cyanosis", r"homocysteine", r"cs:HCY",
    ],
    "Metabolic / adipose / endocrine pancreas": [
        r"obes", r"adipo", r"diabet", r"insulin", r"glucose", r"hyperglyc", r"hypoglyc",
        r"gluconeo", r"glycoly", r"dyslipid", r"triglycer", r"cholesterol(?! side)", r"fatty acid",
        r"(beta|β)[- ]oxidation", r"lipogen", r"lipid (accumul|metabol|storage|droplet|homeostasis|synthesis)",
        r"metabolic (syndrome|disorder|disease|rate)", r"pancreatic (beta|β|islet)",
        r"(beta|β)[- ]cell", r"islet", r"ketos", r"weight gain", r"cs:PPAR(γ|gamma| gamma|G\b)",
        r"energy (metabolism|homeostasis|balance|reserve|budget|expenditure)", r"cs:LDL", r"cs:HDL",
        r"thermogen", r"brown fat", r"adiposity",
        r"cs:PPAR", r"cs:LXR", r"liver X receptor", r"cs:SREBP?F?", r"cs:PCSK9", r"proprotein convertase",
        r"cs:ApoB", r"cs:HMG-CoA", r"mevalonate", r"acetyl-CoA carboxylase", r"cs:DGAT", r"perilipin",
        r"fat mass", r"body mass index", r"cs:GLUT4", r"high fat diet", r"lipid (degradation|efflux)",
        r"efflux of lipid", r"acyl-CoA", r"metabolic impairment", r"sphingolipid", r"ceramide",
    ],
}

# Organ-directed toxicity type implied by each organ system.
ORGAN_SYSTEM_TO_TOXICITY_TYPE = {
    "Liver / hepatobiliary": "Hepatotoxicity",
    "Nervous system": "Neurotoxicity",
    "Immune system": "Immunotoxicity / inflammation",
    "Kidney / urinary system": "Nephrotoxicity",
    "Cardiovascular system": "Cardiovascular toxicity",
    "Respiratory system": "Respiratory toxicity",
    "Reproductive system": "Reproductive toxicity",
    "Endocrine system": "Endocrine disruption",
    "Gastrointestinal system": "Gastrointestinal toxicity",
    "Skin": "Dermal toxicity",
    "Sensory organs (eye, ear, olfaction)": "Sensory organ toxicity (ocular / oto / olfactory)",
    "Musculoskeletal system": "Musculoskeletal toxicity",
    "Blood / hematopoietic system": "Hematotoxicity",
    "Metabolic / adipose / endocrine pancreas": "Metabolic disruption",
}

# Cross-cutting toxicity types, not tied to one organ system.
TOXICITY_TYPE_RULES = {
    "Carcinogenicity / proliferative lesions": [
        r"tumo(u)?r", r"cancer", r"carcin", r"adenoma", r"neoplas", r"sarcoma", r"leuk(a)?emi",
        r"lymphoma", r"mesothelioma", r"papilloma", r"melanoma", r"glioma", r"leiomyoma",
        r"metasta", r"malignan", r"oncogen", r"preneoplas", r"hyperplasia", r"altered foci",
        r"clonal expansion", r"cs:HCC\b", r"blastoma",
    ],
    "Genotoxicity / mutagenicity": [
        r"cs:DNA (damage|adduct|strand|break|alkyl|repair|double|lesion|crosslink|cross-link)",
        r"(damage|alkylation|oxidation|adducts?|breaks?),? (of|to|in) DNA", r"DNA damage",
        r"mutat", r"mutagen", r"genotox", r"clastogen", r"aneuploid", r"aneugen",
        r"chromosom", r"micronucle", r"strand break", r"double[- ]strand", r"topoisomerase",
        r"8-oxo", r"heritable", r"genomic instability", r"sister chromatid", r"DNA adduct",
        r"inadequate DNA repair", r"cs:DSB",
    ],
    "Developmental toxicity": [
        r"(?<!handbook )(?<!tumor )(?<!tumour )(?<!cancer )develop(?!ment of an(a)?emia)", r"embryo", r"f(o)?etal", r"f(o)?etus", r"teratogen", r"malform",
        r"birth defect", r"congenital", r"neural tube", r"cleft", r"in utero", r"prenatal",
        r"perinatal", r"postnatal", r"neonat", r"offspring", r"child", r"infant",
        r"metamorph", r"larva", r"hatch", r"morphogen", r"organogenesis", r"pups?\b",
        r"post-?implantation loss", r"gestation", r"birth weight", r"juvenile(?! hormone)",
        r"early life[- ]stage", r"cs:ELS\b", r"transgeneration", r"neural crest",
        r"cs:DNT\b", r"puberty", r"anogenital", r"hypospadia",
        r"cryptorchid", r"nipple", r"swim bladder inflation", r"molt", r"moult",
        r"resorption", r"miscarriage", r"abortion", r"stillb",
        r"retinoic acid", r"cs:atRA", r"hedgehog", r"smoothen", r"cs:GLI\d", r"folate", r"microcephal",
        r"urethral tube", r"cs:CYP26", r"cs:RALDH", r"cs:TBX1", r"anterior-posterior axis",
    ],
    "Acute toxicity / lethality": [
        r"mortality", r"lethal", r"(?<!cyte )(?<!cell )(?<!cells )(?<!neuron )(?<!neuronal )(?<!programmed )(?<!cellular )(?<!injury/)death(?! receptor)(?! of (neuron|cell))",
        r"(?<!cell )survival(?! of)", r"acute(?![- ](regulatory|phase|myeloid|inflamm|lymph))", r"respiratory (failure|distress|arrest|paralysis|depression)",
        r"organ failure", r"heart failure", r"coma\b", r"poison", r"narcosis", r"asphyxia",
        r"cardiac arrest", r"shock\b", r"sepsis", r"cholinergic crisis",
    ],
    "Ecotoxicity / population-level effects": [
        r"population", r"colony", r"hive", r"ecosystem", r"fish", r"daphni", r"amphibia",
        r"bird", r"avian", r"\bbee(s)?\b", r"honey", r"molt", r"moult", r"chitin", r"cuticle",
        r"vitellogen", r"cs:VTG\b", r"swim bladder", r"eggshell", r"spawn", r"fecund",
        r"sex ratio", r"photosystem", r"photosynth", r"chlorophyll", r"algae", r"plant",
        r"ecdys", r"juvenile hormone", r"metamorph", r"brood", r"foraging", r"gill",
        r"abundance", r"biomass", r"lateral line", r"\bfin\b", r"hatch", r"larva", r"tadpole",
        r"invertebrate", r"insect", r"mollus[ck]", r"imposex", r"predat", r"schooling",
        r"leaf", r"light harvest", r"pollen", r"calvin cycle", r"carbon fixation", r"cs:D1 protein",
        r"oxygen-evolving", r"hemocyanin", r"chitobiase", r"procuticle", r"knickkopf", r"shells?\b",
        r"mantel display", r"oviposition", r"hydroxyecdys", r"osmoregulat", r"plastoquinone",
    ],
    "Cytotoxicity / cellular stress / proliferation (non-organ-specific mechanism)": [
        r"oxidative stress", r"cs:ROS\b", r"reactive oxygen", r"reactive nitrogen", r"cs:RNS\b",
        r"mitochond", r"apopto", r"necro", r"cell death", r"cytotox", r"cs:ER[- ]stress",
        r"endoplasmic reticulum stress", r"unfolded protein", r"autophag", r"mitophag",
        r"lipid peroxid", r"glutathione", r"cs:GSH", r"antioxidant", r"cs:N(RF|rf)2",
        r"cell injury", r"cellular injury", r"cs:ATP\b", r"lysosom", r"ferropto", r"pyropto",
        r"senescen", r"cell cycle", r"proliferat", r"oxidative phosphorylation",
        r"cs:OXPHOS", r"electron transport", r"respiratory chain", r"uncoupling",
        r"membrane (integrity|disrupt|damage|potential|permeab)", r"proteostasis",
        r"protein (oxidation|adduct|misfold|aggregat)", r"redox", r"calcium (overload|influx|homeostasis|dys)",
        r"cs:Ca2\+", r"thiol", r"superoxide", r"peroxynitrite", r"caspase", r"cs:p53",
        r"cell viability", r"cellular respiration",
        r"Ca\+\+", r"(intracellular|cytosolic) calcium", r"microtubul", r"tubulin", r"proteasom", r"misfolded",
        r"cytochrome c\b", r"reactive metabolite", r"cs:PARP", r"cs:Bcl-2", r"cupropto", r"iron accumulation",
        r"cs:mtDNA", r"complex I+\b", r"cs:NADPH oxidase", r"hydrogen peroxide", r"cs:Keap1",
        r"oxidation of membrane", r"calpain", r"telomere", r"tissue/organ damage", r"cell growth",
        r"modified proteins", r"alkylation, protein",
    ],
    "Fibrosis / tissue remodelling": [
        r"fibros", r"fibrot", r"collagen", r"extracellular matrix", r"cs:ECM\b", r"myofibroblast",
        r"fibroblast", r"epithelial[- ]mesenchymal", r"cs:EMT\b", r"cs:TGF", r"scar", r"wound",
        r"tissue (remodel|repair|regenerat)", r"regenerat",
    ],
    "Systemic toxicity (growth / body weight / feeding)": [
        r"body weight", r"(?<!population )(?<!tumor )(?<!tumour )(?<!cell )(?<!oocyte )growth(?! arrest)(?! factor)(?! rate)(?! hormone)(?! plate)",
        r"cachexia", r"feeding", r"food (intake|consumption)", r"starv", r"wasting",
        r"appetite", r"anorexi", r"multi[- ]organ",
    ],
}

# Labels given when no rule fires.
UNCLASSIFIED_ORGAN_SYSTEM = "No organ system identified (generic molecular / cellular event)"
UNCLASSIFIED_TOXICITY_TYPE = "No toxicity type identified"

# Taxa whose presence in a record's structured taxonomic applicability marks it
# as ecotoxicologically relevant. Matched as case-insensitive substrings.
ECOTOX_TAXA = [
    "fish", "zebra", "minnow", "medaka", "trout", "salmon", "goldfish", "bass", "tilapia",
    "danio", "pimephales", "oryzias", "oreochromis", "actinopteri", "teleost",
    "daphnia", "crustacea", "gammarus", "artemia", "arthropod", "insect", "bee", "bombus",
    "apis", "hymenoptera", "lepidoptera", "drosophila", "frog", "xenopus", "amphibia",
    "cynops", "bird", "aves", "quail", "gyps", "gull", "starling", "mallard", "colinus",
    "lemna", "algae", "chlamydomonas", "mollus", "mytilus", "lymnaea", "hydra",
    "invertebrate", "nematode", "elegans", "crocodyl", "testudin",
]
