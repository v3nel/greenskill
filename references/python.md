# Catalogue Python (Django, SQLAlchemy, pandas)

## PY001 — Concaténation de `str` dans une boucle
- **Pourquoi** : le `str` est immuable. CPython optimise parfois `s += x`, mais pas toujours (référence partagée, autres implémentations comme PyPy). C'est un O(n²) potentiel.
- **Correctif** : `parts.append(x)` puis `"".join(parts)`, ou une expression génératrice dans `"".join(...)`.

## PY002 — Appel HTTP dans une boucle
- **Correctif** : un endpoint groupé, un cache (`functools.lru_cache`, `requests-cache`), et **au minimum** une `requests.Session()` réutilisée (keep-alive : pas de nouveau handshake TLS à chaque appel).

## PY003 — Requête ORM/SQL dans une boucle (N+1)
```python
# Avant (Django) : 1 + N requêtes
for bail in Bail.objects.all():
    print(bail.locataire.nom)          # requête cachée à chaque itération !
# Après : 1 requête avec JOIN
for bail in Bail.objects.select_related("locataire").only("id", "locataire__nom"):
    print(bail.locataire.nom)
# Relations multiples : prefetch_related("paiements")
# SQLAlchemy : select(Bail).options(selectinload(Bail.locataire))
```
- **Attention** : l'accès à un attribut de relation dans une boucle est aussi du N+1, même sans appel visible. Cherche `.<relation>.` dans les boucles sur un QuerySet.
- **Mesurer** : `django.test.utils.CaptureQueriesContext`, `assertNumQueries`, ou `echo=True` (SQLAlchemy).

## PY004 — `re.compile` dans une boucle
- **Correctif** : compile au niveau du module. Note : `re.match(motif, s)` dispose d'un petit cache interne, donc le gain y est plus faible ; rejette le candidat si le motif est littéral et la boucle courte.

## PY005 — `iterrows` / `apply(lambda)` sur un DataFrame
- **Pourquoi** : on boucle en Python ligne à ligne, souvent 10 à 100 fois plus lent qu'une opération vectorisée en C.
```python
# Avant
df["ttc"] = df.apply(lambda r: r["ht"] * (1 + r["tva"]), axis=1)
# Après
df["ttc"] = df["ht"] * (1 + df["tva"])
# Conditions : np.where / np.select ; jointures : merge au lieu de lookups dans une boucle
```

## PY006 — `time.sleep` dans une boucle (polling)
- **Correctif** : un événement (`threading.Event.wait`, `asyncio.Event`), un webhook, une file de messages, `watchdog` pour les fichiers ; sinon un backoff exponentiel.

## PY007 — `read()` / `readlines()` sur un fichier entier
- **Correctif** : `for ligne in f:` lit en flux. `pd.read_csv(..., chunksize=..., usecols=[...])` pour les gros CSV.

## PY008 — `list.index` / `list.count` dans une boucle
## PY012 — test `x in collection` dans une boucle
- **Correctif** : `ensemble = set(liste)` avant la boucle, `collections.Counter` pour les comptages, un `dict` pour les index.
- **Attention** : ce sont des règles de faible confiance. Rejette le candidat si l'objet est un `set`, un `dict` ou une `str` (test de sous-chaîne), ou si la liste est petite et constante. Ce sont les faux positifs les plus fréquents du regex.

## PY009 — `deepcopy`
- **Correctif** : copie uniquement ce qui est modifié (`dict(d)`, `list(l)`), ou utilise des structures immuables.

## PY010 — `print` ou log dans une boucle
- **Correctif** : agrège, utilise le niveau `DEBUG` désactivé en production, et le formatage paresseux `logger.debug("x=%s", x)`.

## PY011 — Tri dans une boucle
- **Correctif** : trie une seule fois. `heapq.nsmallest(k, ...)` pour un top-k, `bisect.insort` pour une liste maintenue triée.

## PY013 — Boucle Python caractère par caractère (passe dédiée du pré-scan, trouvée d’abord par profilage)
- **Signe** : `for pos in range(len(data))` avec `data[pos] == '['`. La fonction apparaît en tête de `cProfile` (tottime) et elle est rappelée à chaque modification du texte.
- **Pourquoi** : chaque itération coûte un tour d'interpréteur. Les méthodes de `str` et le module `re` parcourent le texte en C, des dizaines de fois plus vite.
- **Correctif** : n'itérer que sur les caractères utiles (`re.finditer(r'[\[\]]', data)`), et remplir les plages par affectation de tranche (`ends[a:b] = [v] * (b - a)`).
- **Cas réel** : Python-Markdown, `LinkInlineProcessor._findBracketEnds`. Un paragraphe de 2 000 liens passe de 16,2 s à 2,2 s et la documentation complète gagne 8 %. Le HTML est identique, vérifié par différentiel aléatoire sur plus de 200 000 chaînes.
- **Vérifier** : comparer l'ancienne et la nouvelle fonction sur des entrées aléatoires (test différentiel). C'est la meilleure preuve que le comportement est préservé.

## PY014 — File vidée par la tête (`while q: x = q.pop(0)`)
- O(n) par appel, donc O(n²) sur toute la boucle. `collections.deque` (`popleft`, `appendleft`) les ramène en O(1).
- **Attention** : mesure d'abord. Sur Python-Markdown (20 000 blocs), ces appels pesaient environ 3 % du temps, et la liste `blocks` fait partie de l'API publique des extensions. La changer en `deque` casserait les extensions tierces : **écarté**.

## Autres pistes (en revue)
- **Listes intermédiaires inutiles** : `sum([x for x in ...])` → `sum(x for x in ...)` ; `len(list(qs))` → `qs.count()` en Django.
- **`QuerySet` évalué plusieurs fois**, ou `.all()` chargé entièrement juste pour tester l'existence. Utilise `.exists()`.
- **Sérialisation** : `json.dumps` d'objets énormes à chaque requête. Mets-les en cache, pagine.
- **Calcul dans une boucle** de valeurs invariantes, comme `len(x)` ou des constantes : sors-les de la boucle.

## Mesurer en Python
`timeit`, `pytest-benchmark`, `tracemalloc` pour le pic mémoire, `cProfile` + `snakeviz`, `codecarbon` pour une estimation énergétique. Voir `mesure.md`, `scripts/profile_py.py` et `scripts/difftest.py`.
