---
name: greenskill-analyser
description: Détecte et corrige les structures de code qui gaspillent des ressources (CPU, mémoire, entrées/sorties disque, réseau, base de données) pour réduire l'impact écologique d'un logiciel. Utilise ce skill dès que l'utilisateur demande de réduire la consommation, l'empreinte, le coût énergétique ou carbone d'un code (« réduis la consommation de ... », « rends ce code plus sobre / plus green / éco-conçu », « optimise les ressources de ... »), d'auditer l'éco-conception, de trouver des requêtes N+1, des appels réseau ou SQL en boucle, des concaténations en boucle, des recherches quadratiques, du polling, des fichiers chargés entièrement en mémoire ou des assets web trop lourds, ou quand il tape /greenskill-analyser. Couvre C#, Java, JavaScript/TypeScript, Python, PHP, SQL et le front web. Also triggers on "reduce the energy / resource consumption of", "green code review", "eco-design audit".
argument-hint: "[chemin|fichier|fonction] [--corriger]"
---

# GreenSkill Analyser

Le but est de rendre un code **plus sobre** (moins de CPU, de mémoire, d'E/S, de réseau) **sans changer son comportement**. Chaque gain annoncé doit être **mesuré**, ou clairement marqué « estimé ».

Ce skill doit lui-même être sobre en tokens : les scripts font le travail mécanique (repérer, écarter les faux positifs évidents, profiler, comparer), et toi tu ne lis et ne juges que ce qui reste.

## Budget de tokens (à respecter pendant toute l'analyse)

1. **Jamais de lecture d'un dépôt en entier.** Pré-scan d'abord, puis seulement des extraits d'environ ±15 lignes autour des candidats (`Read` avec `offset`/`limit`).
2. **Au plus 3 fichiers lus en entier** sur toute l'analyse, et seulement quand une correction l'exige.
3. **Un catalogue par langage détecté**, et seulement la section de la règle concernée.
4. **Plus de 25 candidats ?** Relance avec `--min-severity medium`. Traite-les dans l'ordre affiché (du plus chaud au plus froid) et arrête-toi quand les suivants sont tous `L l`.
5. **Profil et benchmarks : seulement les sorties compactes** des scripts (`profile_py.py`, `difftest.py`), jamais la sortie brute de cProfile.
6. **Ne relis pas** un fichier déjà lu, et garde des notes courtes au lieu de recopier du code.
7. **Rapport compact** : un tableau ; du code seulement pour les corrections proposées.

## Modes

- **Analyse** (par défaut, et avec `/greenskill-analyser <cible>`) : détecter, trier, chiffrer et proposer. Ne modifie aucun fichier.
- **Correction** : quand l'utilisateur dit « réduis », « corrige », « optimise », ou passe `--corriger`. Applique les corrections une par une, puis vérifie chacune. Si la demande est ambiguë, fais l'analyse et demande quelles corrections appliquer.

## Workflow

Tous les scripts sont dans le dossier de base de ce skill, sous `scripts/`. Ils n'utilisent que la bibliothèque standard de Python.

### 1. Périmètre
Détermine la cible : le fichier, le dossier ou la fonction cités par l'utilisateur. Sans cible, dans un dépôt git : **les fichiers modifiés** (`--changed`, voir l'étape 2). Sinon, le dossier courant. Repère aussi le contexte d'exécution : requête web, traitement par lot, démarrage, interface. C'est ce contexte qui fait la fréquence, donc l'impact.

### 2. Pré-scan déterministe (zéro token de lecture)
```bash
python scripts/prescan.py <cible> --format compact            # dossier ou fichiers
python scripts/prescan.py <dépôt> --changed                   # seulement ce qui a changé depuis HEAD (ou --changed main)
```
Le pré-scan fait déjà une partie du tri à ta place :
- il **écarte automatiquement** les recherches dans une collection déclarée comme `set`/`dict`/`HashSet`/`Set`/`Map` ou dans une petite liste constante (compteur `auto-écartés`) ;
- il **ignore les fichiers de test** (compteur `tests-ignorés` ; `--include-tests` pour les inclure) ;
- il **trie du plus chaud au plus froid** (sévérité × confiance × profondeur de boucle, `B2` = dans 2 boucles) ;
- il repère des schémas sur plusieurs lignes : boucle caractère par caractère (`PY013`, `JS013`), file vidée par la tête (`PY014`, `JS014`).

Chaque ligne est un **candidat**, pas un verdict : le regex ne connaît ni les types venus d'ailleurs ni la fréquence réelle. Autres options : `--min-severity`, `--max-per-rule`, `--exclude <motif>`, `--json`.

### 3. Tri (ta vraie valeur ajoutée)
Pour chaque candidat, dans l'ordre affiché :
- Lis l'extrait et la section de la règle dans `references/<langage>.md`.
- **Confirme ou rejette.** Exemples de rejet : collection importée qui est un `set` (stdlib, autre module), boucle d'initialisation exécutée une fois, liste bornée par la profondeur d'un arbre.
- Évalue la **fréquence** (chemin chaud ou froid) et la **taille des données** (n).

### 3 bis. Profilage, si le code est exécutable (la mesure tranche, pas le regex)
S'il existe un point d'entrée et des données réalistes, profile **avant** de conclure :
```bash
python scripts/profile_py.py --top 12 --projet <dossier_du_code> -- script.py args
python scripts/profile_py.py --projet <dossier> -c "import pkg; pkg.f(données)"
```
Ailleurs : `node --cpu-prof`, `dotnet-trace`, Xdebug, en ne gardant que le top 10.
- Un candidat qui pèse moins de 2 à 3 % du temps est « confirmé mais négligeable » : ne le corrige pas s'il présente un risque.
- Une fonction chaude absente du pré-scan est **prioritaire**.
- Construis aussi un **cas adverse** (gros document, grande table, longue liste) : c'est là que les comportements quadratiques deviennent visibles.

### 4. Recherche complémentaire ciblée (ce que le regex ne voit pas)
Avec Grep, sans lecture exhaustive :
- **le N+1 inter-procédural** : une fonction qui fait un appel base de données ou HTTP, appelée depuis une boucle ailleurs. Cherche ses appelants ;
- **le recalcul complet** à chaque modification de l'entrée (cache invalidé à chaque tour) ;
- **la complexité algorithmique** : boucles imbriquées sur les mêmes collections, tris répétés ;
- **le surchargement de données** : pas de pagination, colonnes ou champs inutiles, payloads énormes ;
- **le cache absent** : le même calcul coûteux refait avec les mêmes entrées ;
- **le front** : voir `references/web-assets.md`.

### 5. Rapport
Gabarit : `templates/rapport.md`. Pour chaque problème confirmé :

| # | Emplacement | Règle | Ressource | Impact | Confiance | Risque du correctif | Correctif proposé | Gain |
|---|---|---|---|---|---|---|---|---|

- **Impact** = sévérité × fréquence × taille des données (`fort` / `moyen` / `faible`).
- **Gain** : `mesuré` (avec le chiffre) ou `estimé` (ordre de grandeur et hypothèse). N'invente jamais un chiffre mesuré.
- Termine par les 3 corrections au meilleur rapport gain/risque, puis par les faux positifs écartés, une ligne chacun : c'est la preuve du tri. Indique aussi le compteur `auto-écartés` du pré-scan.

### 6. Correction (mode correction uniquement)
Pour chaque correction validée, dans l'ordre du rapport :
1. Fais le **plus petit changement** qui supprime le gaspillage, dans le style du code existant.
2. **Prouve que le comportement est préservé** :
   - fonction pure (entrée → sortie) : test différentiel contre l'ancienne version
     ```bash
     git show HEAD:chemin/module.py > <scratch>/ancien.py
     python scripts/difftest.py <scratch>/ancien.py:fonction chemin/module.py:fonction --gen str [--package pkg]
     ```
   - sinon : ordre des résultats, valeurs nulles, exceptions, concurrence, fraîcheur des données si tu ajoutes un cache.
3. **Lance les tests existants.** S'il n'y en a pas, ajoute un test de caractérisation minimal ou compare les sorties avant/après.
4. **Mesure** avec la méthode de `references/mesure.md` (médiane de plusieurs passes, même machine) : temps CPU, allocations, nombre de requêtes, octets. Écris le résultat avant/après dans le rapport.
5. Si un test ou le différentiel échoue, annule la correction et signale-le. Ne passe jamais un test à l'as.

### 7. Bilan de rentabilité
À la fin, rappelle à l'utilisateur de noter le coût en tokens de la session (`/cost`, ou `usage` en mode `claude -p --output-format json`). Reporte les tokens et le gain mesuré dans `python scripts/rentabilite.py --tokens-entree … --tokens-cache … --tokens-sortie … --gain-cpu-s … --executions-jour …` (hypothèses modifiables dans `scripts/hypotheses.json`), qui calcule le nombre d'exécutions à partir duquel l'analyse est rentabilisée.

## Éco-conception en continu (proposer à l'utilisateur, ne pas installer sans accord)
Pré-scan bloquant dans un hook git pre-commit ou en CI, sur les seuls fichiers modifiés :
```bash
python scripts/prescan.py . --staged --min-severity high --fail-on high
```

## Catalogues

| Fichier | Contenu |
|---|---|
| `references/csharp.md` | C# / .NET, EF Core, LINQ |
| `references/java.md` | Java, JPA/Hibernate, streams |
| `references/javascript.md` | JS/TS, Node, React/Vue |
| `references/python.md` | Python, Django/SQLAlchemy, pandas |
| `references/php.md` | PHP, Laravel/Symfony/Doctrine |
| `references/sql-orm.md` | SQL et ORM, tous langages |
| `references/web-assets.md` | Images, polices, bundles, cache HTTP |
| `references/mesure.md` | Mesurer avant/après et calculer la rentabilité tokens/énergie |

## Garde-fous

- Correction > performance : aucun gain ne justifie un changement de comportement.
- Pas de micro-optimisation illisible sur du code froid.
- Un cache doit avoir une invalidation claire et une taille bornée.
- Le parallélisme n'est pas de la sobriété : il réduit la durée, pas forcément l'énergie. Préfère le regroupement (batch) et la suppression du travail inutile.
- Ne change pas une API publique (signature, type d'un paramètre exposé aux extensions) pour un gain : signale-le plutôt.
