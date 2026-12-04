# Catalogue PHP (Laravel, Symfony/Doctrine, PDO)

## PH001 — Requête base de données dans une boucle (N+1)
```php
// Avant (Laravel) : 1 + N requêtes
foreach (Bail::all() as $bail) { echo $bail->locataire->nom; }
// Après : 2 requêtes
foreach (Bail::with('locataire:id,nom')->get(['id', 'locataire_id']) as $bail) { echo $bail->locataire->nom; }
// Doctrine : JOIN FETCH dans le DQL, ou ->addSelect('l')->leftJoin('b.locataire', 'l')
// PDO : WHERE id IN (?, ?, ?) avec un seul prepare
```
- **Astuce** : `Model::preventLazyLoading()` (Laravel) fait apparaître tous les N+1 en développement.

## PH002 — Appel HTTP dans une boucle
- **Correctif** : un endpoint groupé, un cache (`Cache::remember`), `curl_multi` ou `Http::pool` (Laravel) si c'est inévitable.

## PH003 — `count()` dans la condition d'un `for`
```php
for ($i = 0; $i < count($lots); $i++)            // count() réévalué à chaque tour
for ($i = 0, $n = count($lots); $i < $n; $i++)   // calculé une seule fois
// ou foreach ($lots as $lot)
```

## PH004 — `in_array` dans une boucle (O(n²))
```php
$index = array_flip($ids);              // une seule fois
foreach ($items as $it) { if (isset($index[$it['id']])) { ... } }   // O(1)
```

## PH005 — `array_merge` dans une boucle
- **Pourquoi** : chaque appel recopie tout le tableau accumulé, ce qui fait O(n²).
- **Correctif** : `$parts[] = $x;` dans la boucle, puis `array_merge(...$parts)` une seule fois après.

## PH006 — `file_get_contents` / `file()` sur un gros fichier
- **Correctif** : `fopen` + `fgets`, `SplFileObject`, ou un générateur (`yield`) pour garder une mémoire constante.

## Autres pistes (en revue)
- **Concaténation `.=` dans une boucle** : c'est plutôt efficace en PHP. Ne corrige pas, sauf pour une sortie énorme (préfère `implode`).
- **Sessions et autoload** : `composer dump-autoload -o` en production ; OPcache activé.
- **Doctrine** : `getArrayResult()` ou des DTO pour la lecture seule, la pagination (`Paginator`), éviter `findAll()`.
- **Twig / Blade** : ne mets pas de requêtes dans les templates. Utilise le cache de fragments.

## Mesurer en PHP
`hrtime(true)`, `memory_get_peak_usage()`, Xdebug profiler, Blackfire, Laravel Debugbar ou Telescope (nombre de requêtes), le Symfony profiler.
