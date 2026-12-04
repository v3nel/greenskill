# Catalogue C# / .NET

Chaque entrée : **pourquoi ça consomme** → **correctif** → **attention** (quand ne pas corriger). Les identifiants correspondent à `prescan.py`.

## CS001 — Concaténation de chaîne dans une boucle
- **Pourquoi** : `string` est immuable. Chaque `+=` alloue une nouvelle chaîne et recopie tout, ce qui fait O(n²) en CPU et beaucoup de travail pour le GC.
- **Correctif** :
```csharp
// Avant
string csv = "";
foreach (var l in lignes) csv += l.Nom + ";" + l.Montant + "\n";
// Après
var sb = new StringBuilder(lignes.Count * 32);
foreach (var l in lignes) sb.Append(l.Nom).Append(';').Append(l.Montant).Append('\n');
string csv = sb.ToString();
// ou : string.Join("\n", lignes.Select(l => $"{l.Nom};{l.Montant}"))
```
- **Attention** : rejette le candidat si la variable est numérique, ou si la boucle a moins d'une dizaine d'itérations bornées.

## CS002 — `new Regex(...)` dans une boucle
- **Pourquoi** : le motif est analysé, et éventuellement compilé, à chaque itération.
- **Correctif** : `private static readonly Regex R = new(@"...", RegexOptions.Compiled);`. En .NET 7 et plus, utilise `[GeneratedRegex(@"...")] private static partial Regex R();`, qui génère le code à la compilation.

## CS003 — `Count() > 0`
- **Pourquoi** : sur un `IEnumerable`, `Count()` parcourt toute la séquence. Sur un `IQueryable`, il exécute un `COUNT(*)` complet.
- **Correctif** : `Any()`. Si la source est une `List`, utilise la propriété `.Count`, qui ne coûte rien.

## CS004 — `.ToList()` puis LINQ
- **Pourquoi** : la collection est copiée en mémoire. Sur un `IQueryable` (EF Core), le filtre s'exécute **côté client** après le chargement de toute la table.
- **Correctif** : `db.Lots.Where(l => l.Actif).Select(l => new { l.Id, l.Surface }).ToList()`. Filtre et projette avant de matérialiser.
- **Mesurer** : le nombre de lignes et d'octets lus (log SQL EF : `LogTo(Console.WriteLine)`).

## CS005 — Requête base de données dans une boucle (N+1)
- **Pourquoi** : chaque itération fait un aller-retour réseau vers la base, plus le parsing, le plan d'exécution et la matérialisation. Avec 1 000 éléments, on fait 1 001 requêtes au lieu d'une ou deux.
- **Correctif** :
```csharp
// Avant
foreach (var bail in baux)
    bail.Locataire = await db.Locataires.FirstOrDefaultAsync(l => l.Id == bail.LocataireId);
// Après : une seule requête
var ids = baux.Select(b => b.LocataireId).Distinct().ToList();
var locataires = await db.Locataires.Where(l => ids.Contains(l.Id)).ToDictionaryAsync(l => l.Id);
foreach (var bail in baux) bail.Locataire = locataires.GetValueOrDefault(bail.LocataireId);
// ou, si la navigation existe : db.Baux.Include(b => b.Locataire)
```
- **Attention** : le chargement paresseux (lazy loading) des proxies EF fait du N+1 caché, sans appel visible. Cherche `virtual` sur les propriétés de navigation et `UseLazyLoadingProxies`. Si la liste d'ids est énorme (plusieurs milliers), découpe-la en lots.
- **Mesurer** : le nombre de requêtes SQL (intercepteur EF ou logs) et le temps total.

## CS006 — `new HttpClient()`
- **Pourquoi** : chaque instance ouvre ses propres connexions, ce qui répète le handshake TCP/TLS et laisse des sockets en TIME_WAIT.
- **Correctif** : `IHttpClientFactory` (`services.AddHttpClient<MonClient>()`) ou une instance `static readonly` partagée.

## CS007 — Appel HTTP dans une boucle
- **Correctif** : utilise un endpoint groupé (`POST /items/batch`), sinon un cache (`IMemoryCache` avec expiration), sinon un parallélisme **borné** (`Parallel.ForEachAsync` avec `MaxDegreeOfParallelism`). Le parallélisme réduit la latence, mais pas le nombre d'appels.

## CS008 — `File.ReadAllText/Lines/Bytes`
- **Correctif** : `foreach (var l in File.ReadLines(path))` lit en flux, avec une mémoire constante. Ne corrige que si le fichier peut être gros (imports, logs).

## CS009 — `.Result` / `.Wait()`
- **Pourquoi** : bloque un thread du pool pendant l'E/S. Le serveur doit alors créer plus de threads, qui consomment chacun de la mémoire, et cela peut provoquer un interblocage.
- **Correctif** : `await` de bout en bout (async all the way).

## CS010 — `List.Contains` / `IndexOf` dans une boucle
- **Correctif** : `var set = new HashSet<int>(liste);` avant la boucle. Les recherches passent en O(1).
- **Attention** : rejette le candidat si la collection est déjà un `HashSet` ou un `Dictionary`, ou si c'est un `string.Contains`.

## CS011 — `Thread.Sleep` / `Task.Delay` dans une boucle (polling)
- **Correctif** : un événement (`Channel<T>`, `FileSystemWatcher`, un webhook, une file de messages), ou au minimum un backoff exponentiel avec une limite.

## CS012 — `OrderBy(...).First()`
- **Correctif** : `MinBy(x => x.Prix)` en .NET 6 et plus. On passe de O(n log n) à O(n).

## CS014 — Retrait ou insertion en tête de liste dans une boucle
- `list.RemoveAt(0)` / `list.Insert(0, x)` décalent toute la liste. Utilise `Queue<T>` (Dequeue), `LinkedList<T>` ou un index de lecture.

## Autres pistes (non détectées par regex, à chercher en revue)
- **Boxing** : un `struct` passé en `object`, ou `ArrayList`. Utilise les génériques.
- **Exceptions comme contrôle de flux** : `try { int.Parse } catch`. Utilise `int.TryParse`.
- **`IEnumerable` énuméré plusieurs fois** : une même requête LINQ parcourue deux fois (`Count()` puis `foreach`).
- **`params` / LINQ dans du code très chaud** : peut créer des allocations. Utilise `Span<T>`, `ArrayPool<T>`.
- **Logs** : du `_logger.LogDebug($"...")` interpolé même quand le niveau est désactivé. Utilise des templates structurés ou `LoggerMessage`.
- **EF Core** : `AsNoTracking()` pour la lecture seule, la pagination `Skip/Take`, et la projection `Select` au lieu des entités complètes.

## Mesurer en C#
BenchmarkDotNet avec `[MemoryDiagnoser]` mesure le temps et les allocations. Voir `mesure.md`.
