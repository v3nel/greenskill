#!/usr/bin/env python3
"""GreenSkill pré-scan : détection déterministe des structures de code énergivores.

Le script ne dépend que de la bibliothèque standard. Il lit le code une seule fois,
suit grossièrement le contexte de boucle (accolades ou indentation) et applique des
règles regex. Il produit des CANDIDATS, que l'IA trie ensuite : c'est ce qui permet
à l'IA de ne pas lire tout le dépôt, et donc d'économiser des tokens.

Pour réduire le travail de l'IA, il écarte lui-même les faux positifs évidents
(collection déclarée comme set/dict/HashSet/Set, petite liste constante, fichiers de test)
et classe les candidats par « chaleur » (sévérité × confiance × profondeur de boucle).

Usage :
    python prescan.py <chemin> [<chemin> ...] [--format compact|json|summary]
                      [--min-severity low|medium|high] [--max-per-rule N]
                      [--exclude MOTIF] [--rules R1,R2] [--include-tests]
                      [--changed [REF] | --staged] [--fail-on low|medium|high]
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import sys
from dataclasses import dataclass, asdict

SEVERITY_ORDER = {"low": 0, "medium": 1, "high": 2}

LANG_BY_EXT = {
    ".cs": "csharp",
    ".java": "java", ".kt": "java",
    ".js": "js", ".jsx": "js", ".ts": "js", ".tsx": "js", ".mjs": "js", ".cjs": "js",
    ".vue": "js", ".svelte": "js",
    ".py": "python",
    ".php": "php",
    ".sql": "sql",
    ".html": "web", ".htm": "web", ".twig": "web", ".cshtml": "web", ".razor": "web",
    ".css": "css", ".scss": "css", ".less": "css",
}
BRACE_LANGS = {"csharp", "java", "js", "php"}
ASSET_EXT = {".png": 200, ".jpg": 200, ".jpeg": 200, ".gif": 200, ".bmp": 100, ".tif": 100, ".tiff": 100,
             ".mp4": 2000, ".webm": 2000, ".mov": 2000, ".ttf": 150, ".otf": 150, ".woff": 150,
             ".js": 500, ".css": 200}  # seuils en Ko
SKIP_DIRS = {".git", "node_modules", "bin", "obj", "dist", "build", "out", "target", "vendor",
             ".venv", "venv", "env", "__pycache__", ".next", ".nuxt", "coverage", ".idea", ".vs",
             "packages", "bower_components", ".gradle", ".mypy_cache", ".pytest_cache"}
MAX_LINE_LEN = 400  # au-delà : probablement du code minifié ou généré


@dataclass
class Rule:
    id: str
    langs: tuple
    pattern: str
    severity: str
    confidence: str
    resource: str
    message: str
    in_loop: bool = False      # ne s'applique que dans une boucle
    flags: int = 0

    def __post_init__(self):
        self.rx = re.compile(self.pattern, self.flags)


DB_CALL = r"(?:_?db|_?context|_?dbContext|ctx|session|_?repo\w*|_?repository\w*|em|entityManager)\.\w+"
RULES = [
    # ---------------- C# ----------------
    Rule("CS001", ("csharp",), r"\w\s*\+=\s*[^;]*(?:\"|\.ToString\(|string\.(?:Format|Concat|Join))", "high", "medium", "CPU+mémoire",
         "Concaténation de chaîne dans une boucle (copie O(n²)) → StringBuilder / string.Join", True),
    Rule("CS002", ("csharp",), r"new\s+Regex\s*\(", "medium", "high", "CPU",
         "Regex construite dans une boucle → static readonly + RegexOptions.Compiled ou [GeneratedRegex]", True),
    Rule("CS003", ("csharp",), r"\.Count\(\)\s*(?:>|!=)\s*0|\.Count\(\)\s*>=\s*1", "low", "high", "CPU",
         "Count() > 0 énumère toute la séquence → Any()"),
    Rule("CS004", ("csharp",), r"\.ToList\(\)\s*\.\s*(?:Where|Select|Count|Any|First|FirstOrDefault|OrderBy)\b", "medium", "high", "mémoire",
         "Matérialisation inutile (ToList puis LINQ) → garder IEnumerable/IQueryable jusqu'au bout"),
    Rule("CS005", ("csharp",), DB_CALL + r"\s*\.?\s*(?:Find|FirstOrDefault|SingleOrDefault|Where|Any|Count|ToList|Include)\w*\s*\(|\.(?:FirstOrDefaultAsync|SingleOrDefaultAsync|FindAsync|ToListAsync|ExecuteReader|ExecuteScalar|ExecuteNonQuery)\s*\(", "high", "medium", "BDD+réseau",
         "Requête base de données dans une boucle (N+1) → requête groupée (Where(ids.Contains)), Include, jointure", True, re.I),
    Rule("CS006", ("csharp",), r"new\s+HttpClient\s*\(", "medium", "high", "réseau+sockets",
         "new HttpClient() → IHttpClientFactory ou instance partagée (épuisement des sockets, handshake TLS répété)"),
    Rule("CS007", ("csharp",), r"\.(?:GetAsync|PostAsync|PutAsync|SendAsync|GetStringAsync|GetFromJsonAsync|PostAsJsonAsync|DownloadString)\s*\(", "high", "medium", "réseau",
         "Appel HTTP dans une boucle → endpoint groupé (batch), cache, ou requête unique", True),
    Rule("CS008", ("csharp",), r"File\.ReadAll(?:Text|Lines|Bytes)\s*\(", "low", "medium", "mémoire",
         "Fichier chargé entièrement en mémoire → File.ReadLines / StreamReader si le fichier peut être gros"),
    Rule("CS009", ("csharp",), r"\.Result\b(?!\s*=)|\.Wait\(\)|\.GetAwaiter\(\)\.GetResult\(\)", "medium", "medium", "threads",
         "Blocage synchrone sur une tâche asynchrone → await (thread bloqué, risque d'interblocage)"),
    Rule("CS010", ("csharp", "java"), r"\.(?:Contains|IndexOf|indexOf|contains)\s*\(", "medium", "low", "CPU",
         "Recherche linéaire dans une boucle (O(n²) si la collection est une liste) → HashSet / Dictionary", True),
    Rule("CS011", ("csharp",), r"Thread\.Sleep\s*\(|Task\.Delay\s*\(", "medium", "medium", "CPU+réveils",
         "Attente active / polling dans une boucle → événement, notification, backoff exponentiel", True),
    Rule("CS012", ("csharp",), r"\.(?:OrderBy|OrderByDescending)\s*\([^)]*\)\s*\.\s*(?:First|FirstOrDefault)\s*\(", "low", "high", "CPU",
         "Tri complet pour prendre un seul élément → MinBy/MaxBy (O(n) au lieu de O(n log n))"),
    # ---------------- Java ----------------
    Rule("JV001", ("java",), r"\w\s*\+=\s*[^;]*\"|\b(\w+)\s*=\s*\1\s*\+\s*[^;]*\"", "high", "medium", "CPU+mémoire",
         "Concaténation de String dans une boucle → StringBuilder", True),
    Rule("JV002", ("java",), r"Pattern\.compile\s*\(|\.matches\s*\(\s*\"|\.replaceAll\s*\(|\.split\s*\(\s*\"[^\"]{2,}", "medium", "medium", "CPU",
         "Expression régulière compilée à chaque itération → Pattern static final", True),
    Rule("JV003", ("java",), r"(?:repository|repo|em|entityManager|session|jdbcTemplate)\w*\.\w+\s*\(", "high", "medium", "BDD+réseau",
         "Accès base de données dans une boucle (N+1) → findAllById, JOIN FETCH, @BatchSize", True, re.I),
    Rule("JV004", ("java",), r"new\s+(?:RestTemplate|URL)\s*\(|HttpClient\.newHttpClient\s*\(|\.send\s*\(", "high", "low", "réseau",
         "Appel réseau ou client HTTP créé dans une boucle → client partagé, appel groupé", True),
    # ---------------- JavaScript / TypeScript ----------------
    Rule("JS001", ("js",), r"\b(?:fetch|axios(?:\.\w+)?|\$\.(?:ajax|get|post)|http\.(?:get|request)|got)\s*\(", "high", "medium", "réseau",
         "Appel réseau dans une boucle → endpoint groupé, Promise.all borné ou cache", True),
    Rule("JS002", ("js",), r"\bawait\b", "medium", "low", "latence+réseau",
         "await séquentiel dans une boucle → regrouper les appels (batch) ou paralléliser de façon bornée", True),
    Rule("JS003", ("js",), r"\bsetInterval\s*\(", "medium", "medium", "CPU+réseau+batterie",
         "Polling par setInterval → WebSocket / SSE / événements, ou intervalle adaptatif suspendu quand l'onglet est caché"),
    Rule("JS004", ("js",), r"JSON\.parse\s*\(\s*JSON\.stringify\s*\(", "medium", "high", "CPU+mémoire",
         "Clonage profond par JSON → structuredClone ou copie ciblée (souvent un clone n'est pas nécessaire)"),
    Rule("JS005", ("js",), r"\.(?:find|findIndex|includes|indexOf|filter|some)\s*\(", "medium", "low", "CPU",
         "Recherche linéaire dans une boucle (O(n²)) → indexer avec Map/Set avant la boucle", True),
    Rule("JS006", ("js",), r"document\.(?:querySelector(?:All)?|getElementById|getElementsBy\w+)\s*\(", "low", "medium", "CPU",
         "Requête DOM répétée dans une boucle → mettre l'élément en cache hors de la boucle", True),
    Rule("JS007", ("js",), r"import\s+\w+\s+from\s+['\"](?:lodash|moment|rxjs|date-fns|antd|@mui/material|@mui/icons-material)['\"]|require\(\s*['\"](?:lodash|moment)['\"]\s*\)|import\s+\*\s+as\s+\w+\s+from\s+['\"](?:lodash|date-fns|@mui/icons-material)['\"]", "medium", "high", "réseau+mémoire",
         "Import d'une bibliothèque entière → import ciblé (lodash/xxx), ou API native (Intl, Date) ; alourdit le bundle"),
    Rule("JS008", ("js",), r"=\s*\[\s*\.\.\.\s*\w+\s*,|=\s*\{\s*\.\.\.\s*\w+\s*,|[\(\[\{]\s*\.\.\.\s*acc\w*\s*,|\.concat\s*\(", "high", "medium", "CPU+mémoire",
         "Copie complète du tableau/objet à chaque itération (O(n²)) → push / mutation locale", True),
    Rule("JS009", ("js",), r"\bnew\s+RegExp\s*\(", "low", "high", "CPU",
         "RegExp construite dans une boucle → la créer une seule fois hors de la boucle", True),
    Rule("JS010", ("js",), r"\b(?:readFileSync|writeFileSync|execSync|readdirSync)\s*\(", "medium", "medium", "E/S+threads",
         "E/S synchrones (bloquent la boucle d'événements) → versions async / streams"),
    Rule("JS011", ("js",), r"\.(?:findOne|findById|findByPk|findUnique|findFirst|findMany|findAll|aggregate|query|execute)\s*\(", "high", "medium", "BDD+réseau",
         "Requête base de données dans une boucle (N+1) → $in / WHERE IN / include", True),
    Rule("JS012", ("js",), r"console\.(?:log|debug|info)\s*\(", "low", "medium", "E/S",
         "Journalisation dans une boucle → agréger, ou désactiver en production", True),
    # ---------------- Python ----------------
    Rule("PY001", ("python",), r"\+=\s*(?:[rbuf]*['\"]|str\(|\w+\s*\+\s*[rbuf]*['\"])", "medium", "medium", "CPU+mémoire",
         "Concaténation de str dans une boucle → liste + ''.join() ou io.StringIO", True),
    Rule("PY002", ("python",), r"\brequests\.(?:get|post|put|patch|delete|request)\s*\(|\bhttpx\.\w+\s*\(|\burlopen\s*\(|\bsession\.(?:get|post)\s*\(", "high", "medium", "réseau",
         "Appel HTTP dans une boucle → endpoint groupé, cache, requests.Session réutilisée", True),
    Rule("PY003", ("python",), r"\.objects\.(?:get|filter|exclude|all|count)\s*\(|\.query\s*\(|\.execute\s*\(|\.scalars?\s*\(", "high", "medium", "BDD+réseau",
         "Requête ORM/SQL dans une boucle (N+1) → select_related/prefetch_related, IN (...), jointure", True),
    Rule("PY004", ("python",), r"\bre\.compile\s*\(", "medium", "high", "CPU",
         "re.compile dans une boucle → compiler une seule fois au niveau du module", True),
    Rule("PY005", ("python",), r"\.iterrows\s*\(|\.itertuples\s*\(|\.apply\s*\(\s*lambda", "high", "high", "CPU",
         "Itération ligne à ligne sur un DataFrame → opérations vectorisées pandas/numpy"),
    Rule("PY006", ("python",), r"\btime\.sleep\s*\(", "medium", "medium", "CPU+réveils",
         "Polling (sleep dans une boucle) → événement, webhook, file de messages ou backoff", True),
    Rule("PY007", ("python",), r"\.readlines\s*\(\s*\)|\.read\s*\(\s*\)", "low", "medium", "mémoire",
         "Fichier lu entièrement en mémoire → itérer sur le fichier ligne à ligne / par blocs"),
    Rule("PY008", ("python",), r"\.index\s*\(|\.count\s*\(\s*[^)'\"]", "low", "low", "CPU",
         "list.index / list.count dans une boucle (O(n²)) → dict / collections.Counter", True),
    Rule("PY012", ("python",), r"\bif\s+(?![rbuf]*['\"])[^:]+\s+(?:not\s+)?in\s+[\w.]+\s*:", "low", "low", "CPU",
         "Test d'appartenance dans une boucle : O(n²) si la collection est une list → set / dict", True),
    Rule("PY009", ("python",), r"\bdeepcopy\s*\(", "low", "medium", "CPU+mémoire",
         "deepcopy (souvent dans une boucle) → copie ciblée ou structure immuable", True),
    Rule("PY010", ("python",), r"\bprint\s*\(|\blog(?:ger|ging)?\.(?:debug|info)\s*\(", "low", "low", "E/S",
         "Sortie/journal dans une boucle → agréger, niveau de log adapté", True),
    Rule("PY011", ("python",), r"\.(?:sort|sorted)\s*\(|\bsorted\s*\(", "medium", "low", "CPU",
         "Tri dans une boucle → trier une seule fois, ou utiliser heapq / bisect", True),
    # ---------------- PHP ----------------
    Rule("PH001", ("php",), r"->(?:query|prepare|execute|find|findOneBy|findBy|first|get)\s*\(|::(?:find|where|query|select)\s*\(|\bmysqli_query\s*\(|\bDB::", "high", "medium", "BDD+réseau",
         "Requête base de données dans une boucle (N+1) → with()/eager loading, WHERE IN, JOIN", True),
    Rule("PH002", ("php",), r"\bfile_get_contents\s*\(\s*['\"]https?:|\bcurl_exec\s*\(|->request\s*\(", "high", "medium", "réseau",
         "Appel HTTP dans une boucle → appel groupé, cache, curl_multi", True),
    Rule("PH003", ("php",), r"for\s*\(\s*[^;]*;\s*[^;]*\b(?:count|sizeof|strlen)\s*\(", "medium", "high", "CPU",
         "count()/strlen() réévalué à chaque tour de boucle → calculer une seule fois avant"),
    Rule("PH004", ("php",), r"\bin_array\s*\(|\barray_search\s*\(", "medium", "medium", "CPU",
         "in_array dans une boucle (O(n²)) → array_flip + isset / clés de tableau", True),
    Rule("PH005", ("php",), r"\barray_merge\s*\(\s*\$(\w+)\s*,", "high", "medium", "CPU+mémoire",
         "array_merge dans une boucle (copie à chaque tour) → $a[] = ... ou array_merge(...$parts) après la boucle", True),
    Rule("PH006", ("php",), r"\bfile_get_contents\s*\((?!\s*['\"]https?:)|\bfile\s*\(", "low", "low", "mémoire",
         "Fichier lu entièrement en mémoire → fopen/fgets ou SplFileObject"),
    # ---------------- SQL (dans .sql ET dans les chaînes de tous les langages) ----------------
    Rule("SQL001", ("sql", "csharp", "java", "js", "python", "php"), r"\bSELECT\s+\*\s+FROM\b", "medium", "high", "BDD+réseau+mémoire",
         "SELECT * → sélectionner uniquement les colonnes utiles", False, re.I),
    Rule("SQL002", ("sql", "csharp", "java", "js", "python", "php"), r"\bLIKE\s+['\"]?%|LIKE\s+CONCAT\s*\(\s*'%'", "medium", "medium", "BDD+CPU",
         "LIKE '%...' (joker en tête) empêche l'usage d'index → recherche plein texte, ou joker en fin seulement", False, re.I),
    Rule("SQL003", ("sql", "csharp", "java", "js", "python", "php"), r"ORDER\s+BY\s+(?:RAND|RANDOM|NEWID)\s*\(\s*\)", "high", "high", "BDD+CPU",
         "ORDER BY RAND() trie toute la table → échantillonnage (TABLESAMPLE) ou tirage d'identifiants", False, re.I),
    Rule("SQL004", ("sql", "csharp", "java", "js", "python", "php"), r"\bWHERE\s+(?:UPPER|LOWER|YEAR|MONTH|DATE|CAST|CONVERT|SUBSTRING|TRIM)\s*\(\s*\w+", "medium", "medium", "BDD+CPU",
         "Fonction appliquée à une colonne dans WHERE (non sargable, index inutilisé) → condition sur la valeur brute / colonne calculée indexée", False, re.I),
    Rule("SQL005", ("sql",), r"\bSELECT\b(?!.*\b(?:LIMIT|TOP|FETCH|WHERE|COUNT|SUM|AVG|MIN|MAX|GROUP)\b)", "low", "low", "BDD+réseau",
         "SELECT sans filtre ni limite → pagination (LIMIT/OFFSET ou keyset)", False, re.I),
    # ---------------- Web / CSS ----------------
    Rule("WEB001", ("web",), r"<img\b(?![^>]*\bloading\s*=)", "low", "medium", "réseau",
         "Image sans loading=\"lazy\" → chargement différé (sauf image au-dessus de la ligne de flottaison)", False, re.I),
    Rule("WEB002", ("web",), r"<video\b[^>]*\bautoplay\b|<video\b(?![^>]*\bpreload\s*=\s*['\"]none)", "medium", "medium", "réseau+CPU",
         "Vidéo en lecture/chargement automatique → preload=\"none\", lecture à la demande", False, re.I),
    Rule("WEB003", ("web",), r"<script\b(?=[^>]*\bsrc=)(?![^>]*\b(?:defer|async|type\s*=\s*['\"]module))", "low", "medium", "CPU+latence",
         "Script bloquant → defer ou async", False, re.I),
    Rule("WEB004", ("web", "css"), r"fonts\.googleapis\.com|@import\s+url\(", "low", "medium", "réseau",
         "Police ou CSS distant importé → auto-héberger en WOFF2 avec sous-ensemble de glyphes, limiter les graisses", False, re.I),
    Rule("WEB005", ("css",), r"animation\s*:[^;]*\binfinite\b", "low", "medium", "CPU+GPU+batterie",
         "Animation infinie → la limiter, respecter prefers-reduced-motion", False, re.I),
]

RULES += [
    # ---------------- Leçons du cas réel (Python-Markdown) ----------------
    # PY013 / JS013 sont émises par une passe dédiée (corps de boucle sur plusieurs lignes).
    Rule("PY013", ("python",), r"(?!x)x", "medium", "medium", "CPU",
         "Boucle Python caractère par caractère → re.finditer / str.find / split (parcours en C) ; "
         "vérifier si la fonction est rappelée à chaque modification de l'entrée"),
    Rule("JS013", ("js",), r"(?!x)x", "medium", "medium", "CPU",
         "Boucle caractère par caractère → regex (matchAll), indexOf, split ; "
         "vérifier si la fonction est rappelée à chaque modification de l'entrée"),
    # PY014 / JS014 : file vidée par la tête (while q: q.pop(0)), quadratique ; passe dédiée aussi.
    Rule("PY014", ("python",), r"(?!x)x", "low", "medium", "CPU",
         "File vidée par la tête (while q: q.pop(0)) : O(n²) → collections.deque.popleft (mesurer d'abord, attention aux API publiques)"),
    Rule("JS014", ("js",), r"(?!x)x", "low", "medium", "CPU",
         "File vidée par la tête (while (q.length) q.shift()) : O(n²) → index de lecture, ou file circulaire"),
    Rule("CS014", ("csharp", "java"), r"\.(?:RemoveAt|remove)\s*\(\s*0\s*\)|\.(?:Insert|add)\s*\(\s*0\s*,", "low", "medium", "CPU",
         "Retrait / insertion en tête de liste en boucle : O(n) par appel → Queue<T> / ArrayDeque / LinkedList", True),
]

# Règles de recherche linéaire : le pré-scan les écarte si la collection est connue pour être hachée ou minuscule
MEMBERSHIP_RECEIVER = {
    "PY012": re.compile(r"\bin\s+([\w.]+)\s*:"),
    "PY008": re.compile(r"([\w.]+)\.(?:index|count)\s*\("),
    "CS010": re.compile(r"([\w.]+)\.(?:Contains|contains|IndexOf|indexOf)\s*\("),
    "JS005": re.compile(r"([\w.]+)\.(?:find|findIndex|includes|indexOf|filter|some)\s*\("),
    "PH004": re.compile(r"(?:in_array|array_search)\s*\([^,]+,\s*\$([\w>-]+)"),
}
_LIT = r"(?:'[^'\\]{0,40}'|\"[^\"\\]{0,40}\"|-?\d+(?:\.\d+)?|true|false|True|False|None|null)"
SMALL_LIST = rf"[\[\(]\s*(?:{_LIT}\s*,\s*){{0,7}}{_LIT}\s*,?\s*[\]\)]"
FACT_RX = {
    "python": {
        "hashed": [
            re.compile(r"^\s*(?:self\.)?(\w+)\s*(?::[^=]+)?=\s*(?:set|frozenset|dict|defaultdict|Counter|OrderedDict)\("),
            re.compile(r"^\s*(?:self\.)?(\w+)\s*(?::[^=]+)?=\s*\{"),
            re.compile(r"(?:self\.)?(\w+)\s*:\s*(?:set|frozenset|dict|Set|FrozenSet|Dict|Mapping|MutableMapping|defaultdict|Counter)\b"),
        ],
        "small": [re.compile(rf"^\s*(?:self\.)?(\w+)\s*(?::[^=]+)?=\s*{SMALL_LIST}\s*(?:#.*)?$")],
    },
    "brace": {
        "hashed": [
            re.compile(r"\b(?:HashSet|ISet|SortedSet|FrozenSet|Dictionary|IDictionary|IReadOnlyDictionary|ConcurrentDictionary|"
                       r"ImmutableHashSet|ImmutableDictionary|Set|HashMap|Map|TreeSet|TreeMap|EnumSet)\s*<[^;=()]*>\??\s+(\w+)"),
            re.compile(r"(\w+)\s*=\s*new\s+(?:HashSet|Dictionary|ConcurrentDictionary|HashMap|TreeSet|TreeMap|Set|Map|WeakSet|WeakMap)\b"),
            re.compile(r"(\w+)\s*=\s*[^;]*\.(?:ToHashSet|ToDictionary|ToFrozenSet)\s*\("),
            re.compile(r"\$(\w+)\s*=\s*array_flip\s*\("),
        ],
        "small": [
            re.compile(rf"\$?(\w+)\s*=\s*(?:new\s*[\w<>]*\s*(?:\[\])?\s*\{{\s*(?:{_LIT}\s*,\s*){{0,7}}{_LIT}\s*\}}|"
                       rf"\[\s*(?:{_LIT}\s*,\s*){{0,7}}{_LIT}\s*,?\s*\])\s*;?\s*$"),
        ],
    },
}
TEST_PATH_RX = re.compile(r"(^|[/\\])(tests?|__tests__|spec|specs)[/\\]|(^|[/\\])test_[^/\\]*\.py$|_test\.(py|go)$|"
                          r"\.(test|spec)\.[jt]sx?$|Tests?\.(cs|java|kt)$|[/\\]Tests?[/\\]", re.I)

# Boucles caractère par caractère (PY013 / JS013)
PY_CHAR_HEADERS = [
    (re.compile(r"^(\s*)for\s+(\w+)\s+in\s+range\(\s*len\(\s*([\w.]+)\s*\)\s*(?:[+-]\s*\d+\s*)?\)\s*:"), "medium",
     lambda i, s: re.compile(rf"\b{re.escape(s)}\[\s*{i}\s*\]\s*(?:==|!=|in\b)\s*[rbu]?['\"]")),
    (re.compile(r"^(\s*)for\s+(\w+)\s+in\s+([\w.]+)\s*:"), "low",
     lambda v, s: re.compile(rf"\b{v}\s*(?:==|!=)\s*[rbu]?(['\"])(?:\\.|[^'\"\\])\1|\b{v}\s+in\s+[rbu]?['\"][^'\"]{{1,12}}['\"]\s*:|"
                             rf"\b{v}\.(?:isdigit|isalpha|isspace|isalnum)\(\)")),
]
JS_CHAR_HEADER = re.compile(r"for\s*\(\s*(?:let|var|int|auto)?\s*(\w+)\s*=\s*0\s*;\s*\1\s*<=?\s*([\w.]+)\.length\s*;")
PY_DRAIN_HEADER = re.compile(r"^(\s*)while\s+(?:len\(\s*)?([\w.]+)\s*\)?\s*(?:>\s*0\s*)?:")
JS_DRAIN_HEADER = re.compile(r"while\s*\(\s*([\w.]+)\.length\s*(?:>\s*0\s*)?\)")


def drain_findings(path, lang, lines, rules_by_id):
    """Repère les files vidées par la tête : while q: x = q.pop(0)  /  while (q.length) q.shift()."""
    out = []
    rule = rules_by_id.get("PY014" if lang == "python" else "JS014")
    if rule is None:
        return out
    for idx, raw in enumerate(lines):
        if lang == "python":
            m = PY_DRAIN_HEADER.match(raw)
            if not m:
                continue
            indent, name = len(m.group(1)), re.escape(m.group(2))
            brx = re.compile(rf"\b{name}\.pop\(\s*0\s*\)")
            for body in lines[idx + 1: idx + 40]:
                if body.strip() and len(body) - len(body.lstrip()) <= indent:
                    break
                if brx.search(body):
                    out.append(make_finding(path, idx + 1, rule, raw, True, 1))
                    break
        else:
            m = JS_DRAIN_HEADER.search(raw)
            if m and any(re.search(rf"\b{re.escape(m.group(1))}\.shift\(\s*\)", b) for b in lines[idx: idx + 20]):
                out.append(make_finding(path, idx + 1, rule, raw, True, 1))
    return out


def char_loop_findings(path, lang, lines, rules_by_id):
    """Repère les boucles qui parcourent une chaîne caractère par caractère et comparent à un caractère."""
    out = drain_findings(path, lang, lines, rules_by_id)
    rid = "PY013" if lang == "python" else "JS013"
    rule = rules_by_id.get(rid)
    if rule is None:
        return out
    for idx, raw in enumerate(lines):
        if lang == "python":
            for hdr, conf, body_rx in PY_CHAR_HEADERS:
                m = hdr.match(raw)
                if not m:
                    continue
                indent, var, seq = len(m.group(1)), m.group(2), m.group(3)
                brx = body_rx(var, seq)
                for body in lines[idx + 1: idx + 40]:
                    if body.strip() and len(body) - len(body.lstrip()) <= indent:
                        break
                    if brx.search(body):
                        f = make_finding(path, idx + 1, rule, raw, True, 1)
                        f.confidence = conf
                        out.append(f)
                        break
                break
        else:
            m = JS_CHAR_HEADER.search(raw)
            if m:
                i, s = m.group(1), re.escape(m.group(2))
                brx = re.compile(rf"\b{s}\[\s*{i}\s*\]\s*(?:===?|!==?)\s*['\"`]|\b{s}\.(?:charAt|charCodeAt|codePointAt)\(\s*{i}\s*\)")
                if any(brx.search(b) for b in lines[idx: idx + 30]):
                    out.append(make_finding(path, idx + 1, rule, raw, True, 1))
    return out


def collect_facts(lang, lines):
    """Noms déclarés comme collections hachées (O(1)) ou comme petites listes constantes, dans ce fichier."""
    kind = "python" if lang == "python" else "brace"
    hashed, small = set(), set()
    for line in lines:
        if len(line) > MAX_LINE_LEN:
            continue
        for rx in FACT_RX[kind]["hashed"]:
            for m in rx.finditer(line):
                hashed.add(m.group(1))
        for rx in FACT_RX[kind]["small"]:
            m = rx.search(line)
            if m:
                small.add(m.group(1))
    if small:
        # une liste qui grandit ensuite n'est pas une petite constante
        text = "\n".join(lines)
        small = {n for n in small if not re.search(
            rf"\b{re.escape(n)}\s*(?:\.\s*(?:append|extend|insert|add|push|unshift|Add|AddRange|Insert)\s*\(|\+=|\[\]\s*=)", text)}
    return hashed, small


def auto_dismiss(f, raw, hashed, small):
    """Vrai si le candidat est un faux positif certain : recherche dans une collection hachée ou minuscule."""
    rx = MEMBERSHIP_RECEIVER.get(f.rule)
    if rx is None:
        return False
    m = rx.search(raw)
    if not m:
        return False
    name = re.split(r"\.|->", m.group(1))[-1].lstrip("$")
    return name in hashed or name in small


def comprehension_start(code):
    """Indice de la parenthèse/crochet qui ouvre la compréhension (… for x in …), ou None."""
    m = re.search(r"\bfor\s+[\w\s,()]+?\s+in\b", code)
    if not m or not code[:m.start()].strip():
        return None
    stack = []
    for i, ch in enumerate(code[:m.start()]):
        if ch in "([{":
            stack.append(i)
        elif ch in ")]}" and stack:
            stack.pop()
    return stack[-1] if stack else None


LOOP_BRACE_RX = re.compile(r"\b(?:for|foreach|while)\s*\(|\bdo\s*(?:\{|$)|\bforeach\s*\(")
LOOP_CALLBACK_RX = re.compile(r"\.(?:forEach|map|flatMap|reduce|each|ForEach|Select|SelectMany)\s*\(\s*(?:async\s*)?(?:\(?[\w\s,]*\)?\s*=>|function\b|\w+\s*=>|\$\w+\s*=>|fn\s*\()", re.I)
PY_LOOP_RX = re.compile(r"^\s*(?:async\s+)?(?:for|while)\b.*:\s*(?:#.*)?$")
PY_COMPREHENSION_RX = re.compile(r"^\s*(?!(?:async\s+)?for\b)\S.*\bfor\s+[\w\s,()]+?\s+in\b")
STRING_RX = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|`(?:\\.|[^`\\])*`')


@dataclass
class Finding:
    file: str
    line: int
    rule: str
    severity: str
    confidence: str
    resource: str
    message: str
    snippet: str
    in_loop: bool
    depth: int = 0          # nombre de boucles englobantes

    @property
    def score(self):
        """Chaleur estimée : sévérité × confiance × profondeur de boucle (pour trier les candidats)."""
        sev = {"low": 1, "medium": 2, "high": 3}[self.severity]
        conf = {"low": 0.4, "medium": 0.7, "high": 1.0}[self.confidence]
        return sev * conf * (1 + 0.5 * max(0, self.depth - 1))


def strip_comments_brace(line: str, state: dict) -> str:
    """Retire les commentaires // et /* */ (état multi-ligne dans `state`)."""
    out, i, n = [], 0, len(line)
    in_str = None
    while i < n:
        c = line[i]
        if state["block"]:
            if line.startswith("*/", i):
                state["block"] = False
                i += 2
            else:
                i += 1
            continue
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(line[i + 1]); i += 2; continue
            if c == in_str:
                in_str = None
            i += 1
            continue
        if c in "\"'`":
            in_str = c; out.append(c); i += 1; continue
        if line.startswith("/*", i):
            state["block"] = True; i += 2; continue
        if line.startswith("//", i):
            break
        if c == "#" and state.get("lang") == "php":
            break
        out.append(c); i += 1
    return "".join(out)


def body_after_header(code: str, m: re.Match) -> str:
    """Texte du corps de boucle situé sur la même ligne que l'en-tête.

    for (a; b; c) x += "y";   ->  x += "y";
    items.forEach(x => f(x))  ->  f(x))
    """
    start = code.find("(", m.start())
    if start < 0:  # do {
        return code[m.end():]
    depth = 0
    for i in range(start, len(code)):
        if code[i] == "(":
            depth += 1
        elif code[i] == ")":
            depth -= 1
            if depth == 0:
                # boucle classique : le corps suit la condition ;
                # callback : le corps s'arrête à la parenthèse fermante (.Select(...).ToList() n'est pas dans la boucle)
                return code[m.end():i] if m.re is LOOP_CALLBACK_RX else code[i + 1:]
    return code[m.end():] if m.re is LOOP_CALLBACK_RX else ""


def scan_brace(path, lang, lines, rules):
    findings = []
    state = {"block": False, "lang": lang}
    stack = []            # une entrée par '{' ouvert : True si c'est un corps de boucle
    pending_loop = False  # en-tête de boucle vu sans '{' : la ligne suivante est le corps
    for idx, raw in enumerate(lines, 1):
        if len(raw) > MAX_LINE_LEN:
            continue
        code = strip_comments_brace(raw, state)
        if not code.strip():
            continue
        nostr = STRING_RX.sub('""', code)
        was_pending = pending_loop
        pending_loop = False
        in_loop_before = any(stack) or was_pending
        depth_before = sum(stack) + (1 if was_pending else 0)
        header =LOOP_BRACE_RX.search(code) or LOOP_CALLBACK_RX.search(code)
        if header and nostr.lstrip().startswith("}") and re.match(r"\s*\}\s*while\b", nostr):
            header = None  # } while (cond);  fin d'un do/while
        # Mise à jour de la pile d'accolades
        local_pending = was_pending or bool(header)
        for ch in nostr:
            if ch == "{":
                stack.append(local_pending)
                local_pending = False
            elif ch == "}":
                if stack:
                    stack.pop()
        if header and "{" not in nostr and not nostr.rstrip().endswith((";", ")")):
            pending_loop = True   # for (...)  puis instruction ou '{' à la ligne suivante
        elif header and "{" not in nostr and LOOP_BRACE_RX.search(code) and nostr.rstrip().endswith(")"):
            pending_loop = True   # while (cond)  sans corps sur la ligne
        # Choix du texte testé par les règles « dans une boucle »
        depth = depth_before
        if in_loop_before:
            loop_text, line_in_loop = code, True
            if header and body_after_header(code, header).strip().strip("{}").strip():
                depth += 1
        elif header:
            loop_text = body_after_header(code, header)
            line_in_loop = bool(loop_text.strip().strip("{}").strip())
            depth = 1
        else:
            loop_text, line_in_loop = "", False
        for r in rules:
            if r.in_loop:
                if line_in_loop and r.rx.search(loop_text):
                    findings.append(make_finding(path, idx, r, raw, True, depth))
            elif r.rx.search(code):
                findings.append(make_finding(path, idx, r, raw, line_in_loop, depth))
    return findings


def scan_python(path, lines, rules):
    findings = []
    loop_indents = []
    in_doc = None
    for idx, raw in enumerate(lines, 1):
        if len(raw) > MAX_LINE_LEN:
            continue
        stripped = raw.strip()
        # docstrings multi-lignes : ignorées
        if in_doc:
            if in_doc in stripped:
                in_doc = None
            continue
        for q in ('"""', "'''"):
            if stripped.startswith(q) and stripped.count(q) == 1:
                in_doc = q
        if in_doc or not stripped or stripped.startswith("#"):
            continue
        code = re.sub(r"\s+#(?![^'\"]*['\"]).*$", "", raw)
        indent = len(raw) - len(raw.lstrip())
        while loop_indents and indent <= loop_indents[-1]:
            loop_indents.pop()
        comp = comprehension_start(code) if PY_COMPREHENSION_RX.search(code) else None
        depth = len(loop_indents) + (1 if comp is not None else 0)
        in_loop = depth > 0
        is_header = bool(PY_LOOP_RX.match(code))
        # Boucle venant seulement d'une compréhension : seul ce qui est DANS la compréhension est répété.
        # re.compile("|".join(x for x in xs)) n'est pas un re.compile dans une boucle.
        loop_text = code if loop_indents else (code[comp:] if comp is not None else "")
        for r in rules:
            if r.in_loop:
                if in_loop and r.rx.search(loop_text):
                    findings.append(make_finding(path, idx, r, raw, True, depth))
            elif r.rx.search(code):
                findings.append(make_finding(path, idx, r, raw, in_loop, depth))
        if is_header:
            loop_indents.append(indent)
    return findings


def scan_plain(path, lines, rules):
    findings = []
    in_comment = False
    for idx, raw in enumerate(lines, 1):
        if len(raw) > MAX_LINE_LEN * 3:
            continue
        code = raw
        if "<!--" in code and "-->" in code:
            code = re.sub(r"<!--.*?-->", "", code)
        code = re.sub(r"--.*$", "", code) if path.lower().endswith(".sql") else code
        if not code.strip():
            continue
        for r in rules:
            if not r.in_loop and r.rx.search(code):
                findings.append(make_finding(path, idx, r, raw, False))
    return findings


def make_finding(path, idx, r, raw, in_loop, depth=0):
    snippet = re.sub(r"\s+", " ", raw.strip())
    snippet = re.sub(r"\s*(//|#|--|<!--|/\*)\s*(ATTENDU|PIEGE)\b.*$", "", snippet)  # marqueurs du corpus de test
    if len(snippet) > 90:
        snippet = snippet[:87] + "..."
    return Finding(path, idx, r.id, r.severity, r.confidence, r.resource, r.message, snippet, in_loop,
                   depth if in_loop else 0)


def scan_assets(path, ext):
    limit = ASSET_EXT.get(ext)
    if limit is None:
        return []
    if ext in (".js", ".css") and (".min." not in path and "bundle" not in path and "chunk" not in path):
        return []
    try:
        size_kb = os.path.getsize(path) / 1024
    except OSError:
        return []
    if size_kb < limit:
        return []
    sev = "high" if size_kb > limit * 4 else "medium"
    if ext in (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff"):
        msg = f"Image de {size_kb:.0f} Ko → redimensionner, convertir en WebP/AVIF, compresser"
    elif ext in (".mp4", ".webm", ".mov"):
        msg = f"Vidéo de {size_kb:.0f} Ko → compresser, réduire la résolution, preload=none"
    elif ext in (".ttf", ".otf", ".woff"):
        msg = f"Police de {size_kb:.0f} Ko → WOFF2 + sous-ensemble de glyphes"
    else:
        msg = f"Bundle de {size_kb:.0f} Ko → code splitting, tree shaking, imports ciblés"
    return [Finding(path, 0, "AST001", sev, "high", "réseau+stockage", msg, f"{size_kb:.0f} Ko", False)]


def iter_files(paths, excludes):
    for p in paths:
        if os.path.isfile(p):
            yield p
            continue
        for root, dirs, files in os.walk(p):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
            for f in files:
                full = os.path.join(root, f)
                rel = full.replace("\\", "/")
                if any(fnmatch.fnmatch(rel, e) or fnmatch.fnmatch(f, e) for e in excludes):
                    continue
                yield full


def scan(paths, excludes=(), rule_filter=None, min_sev="low", include_tests=False, only_files=None):
    findings = []
    stats = {"files": 0, "lines": 0, "tests_skipped": 0, "auto_dismissed": 0}
    for path in iter_files(paths, excludes):
        if only_files is not None and os.path.abspath(path) not in only_files:
            continue
        if not include_tests and TEST_PATH_RX.search(os.path.relpath(path).replace("\\", "/")):
            stats["tests_skipped"] += 1
            continue
        ext = os.path.splitext(path)[1].lower()
        findings += scan_assets(path, ext)
        lang = LANG_BY_EXT.get(ext)
        if lang is None or path.endswith((".min.js", ".min.css")):
            continue
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                lines = fh.read().splitlines()
        except OSError:
            continue
        stats["files"] += 1
        stats["lines"] += len(lines)
        rules = [r for r in RULES if lang in r.langs
                 and SEVERITY_ORDER[r.severity] >= SEVERITY_ORDER[min_sev]
                 and (not rule_filter or r.id in rule_filter)]
        if lang in BRACE_LANGS:
            found = scan_brace(path, lang, lines, rules)
        elif lang == "python":
            found = scan_python(path, lines, rules)
        else:
            found = scan_plain(path, lines, rules)
        if lang in ("python", "js"):
            found += char_loop_findings(path, lang, lines, {r.id: r for r in rules})
        if lang in BRACE_LANGS or lang == "python":
            hashed, small = collect_facts(lang, lines)
            kept = [f for f in found if not auto_dismiss(f, lines[f.line - 1], hashed, small)]
            stats["auto_dismissed"] += len(found) - len(kept)
            found = kept
        findings += found
    findings = [f for f in findings if SEVERITY_ORDER[f.severity] >= SEVERITY_ORDER[min_sev]
                and (not rule_filter or f.rule in rule_filter)]
    # une seule entrée par (fichier, ligne, règle)
    seen, unique = set(), []
    for f in findings:
        key = (f.file, f.line, f.rule)
        if key not in seen:
            seen.add(key)
            unique.append(f)
    return unique, stats


def cap_per_rule(findings, max_per_rule):
    if not max_per_rule:
        return findings, {}
    counts, kept, dropped = {}, [], {}
    for f in findings:
        counts[f.rule] = counts.get(f.rule, 0) + 1
        if counts[f.rule] <= max_per_rule:
            kept.append(f)
        else:
            dropped[f.rule] = dropped.get(f.rule, 0) + 1
    return kept, dropped


def main(argv=None):
    ap = argparse.ArgumentParser(description="GreenSkill pré-scan des structures de code énergivores")
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--format", choices=["compact", "json", "summary"], default="compact")
    ap.add_argument("--json", action="store_true", help="raccourci pour --format json")
    ap.add_argument("--min-severity", choices=list(SEVERITY_ORDER), default="low")
    ap.add_argument("--max-per-rule", type=int, default=25)
    ap.add_argument("--exclude", action="append", default=[])
    ap.add_argument("--rules", help="liste de règles séparées par des virgules")
    ap.add_argument("--include-tests", action="store_true", help="analyser aussi les fichiers de test (ignorés par défaut)")
    ap.add_argument("--changed", nargs="?", const="HEAD", metavar="REF",
                    help="seulement les fichiers modifiés depuis REF (défaut HEAD), non suivis compris")
    ap.add_argument("--staged", action="store_true", help="seulement les fichiers indexés (hook pre-commit)")
    ap.add_argument("--fail-on", choices=list(SEVERITY_ORDER),
                    help="code de sortie 1 si un candidat atteint cette sévérité (CI, pre-commit)")
    args = ap.parse_args(argv)
    fmt = "json" if args.json else args.format
    rule_filter = set(args.rules.split(",")) if args.rules else None

    only_files = None
    if args.changed or args.staged:
        only_files = git_changed_files(args.paths, args.changed, args.staged)
        if only_files is None:
            print("# --changed/--staged : pas de dépôt git ici", file=sys.stderr)
            return 2
    findings, stats = scan(args.paths, args.exclude, rule_filter, args.min_severity, args.include_tests, only_files)
    findings.sort(key=lambda f: (-f.score, f.file, f.line))
    total = len(findings)
    failing = args.fail_on and any(SEVERITY_ORDER[f.severity] >= SEVERITY_ORDER[args.fail_on] for f in findings)
    shown, dropped = cap_per_rule(findings, args.max_per_rule)
    base = os.path.commonpath([os.path.abspath(p) for p in args.paths]) if args.paths else ""
    if os.path.isfile(base):
        base = os.path.dirname(base)

    def rel(p):
        try:
            return os.path.relpath(os.path.abspath(p), base).replace("\\", "/")
        except ValueError:
            return p

    if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except AttributeError:
            pass

    if fmt == "json":
        out = {"stats": {**stats, "findings": total}, "dropped_by_cap": dropped,
               "findings": [{**asdict(f), "file": rel(f.file)} for f in shown]}
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 1 if failing else 0

    by_rule = {}
    for f in findings:
        by_rule[f.rule] = by_rule.get(f.rule, 0) + 1
    if fmt == "summary":
        print(f"{stats['files']} fichiers, {stats['lines']} lignes, {total} candidats")
        msgs = {r.id: r.message for r in RULES}
        msgs["AST001"] = "Fichier statique lourd"
        for rule, n in sorted(by_rule.items(), key=lambda kv: -kv[1]):
            print(f"{n:5d}  {rule}  {msgs.get(rule, '')}")
        print(f"écartés automatiquement : {stats['auto_dismissed']} · fichiers de test ignorés : {stats['tests_skipped']}")
        return 1 if failing else 0

    # compact : le format le moins coûteux à lire pour l'IA, trié du plus chaud au plus froid
    print(f"# base={base} fichiers={stats['files']} lignes={stats['lines']} candidats={total} "
          f"auto-écartés={stats['auto_dismissed']} tests-ignorés={stats['tests_skipped']}")
    print("# fichier:ligne RÈGLE sév conf [Bn=dans n boucles] | extrait   (du plus chaud au plus froid)")
    legend = {}
    for f in shown:
        legend[f.rule] = f.message
        loop = f" B{f.depth}" if f.in_loop and f.depth else (" B" if f.in_loop else "")
        print(f"{rel(f.file)}:{f.line} {f.rule} {f.severity[0].upper()} {f.confidence[0]}{loop} | {f.snippet}")
    if dropped:
        print("# masqués par --max-per-rule : " + ", ".join(f"{k}+{v}" for k, v in dropped.items()))
    print("# règles :")
    for rule, msg in sorted(legend.items()):
        print(f"#  {rule}: {msg}")
    return 1 if failing else 0


def git_changed_files(paths, ref, staged):
    """Chemins absolus des fichiers modifiés (ou indexés) dans le dépôt git qui contient le premier chemin."""
    import subprocess
    start = paths[0] if os.path.isdir(paths[0]) else os.path.dirname(os.path.abspath(paths[0]))
    def git(*a):
        return subprocess.run(["git", *a], cwd=start, capture_output=True, text=True, encoding="utf-8")
    top = git("rev-parse", "--show-toplevel")
    if top.returncode != 0:
        return None
    root = top.stdout.strip()
    if staged:
        names = git("diff", "--cached", "--name-only", "--diff-filter=ACMR").stdout.split("\n")
    else:
        names = git("diff", "--name-only", "--diff-filter=ACMR", ref).stdout.split("\n")
        names += git("ls-files", "--others", "--exclude-standard", "--full-name").stdout.split("\n")
    return {os.path.abspath(os.path.join(root, n.strip())) for n in names if n.strip()}


if __name__ == "__main__":
    sys.exit(main())
