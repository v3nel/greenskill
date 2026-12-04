# Mesurer les gains et la rentabilité du skill

Règle d'or : **un gain sans mesure s'écrit « estimé »**, avec son hypothèse. On ne présente jamais une estimation comme un fait.

## 1. Indicateurs, du plus robuste au plus fragile
| Indicateur | Outil | Pourquoi c'est bon en démo |
|---|---|---|
| Nombre de requêtes SQL / HTTP | logs ORM, compteur, onglet Network | Discret, reproductible, indiscutable |
| Octets transférés / poids des fichiers | taille des fichiers, Network, Lighthouse | Reproductible |
| Allocations mémoire, pic mémoire | BenchmarkDotNet `[MemoryDiagnoser]`, `tracemalloc`, `memory_get_peak_usage` | Peu de bruit |
| Temps CPU | `time.process_time`, BenchmarkDotNet, JMH, `hyperfine` | Bruité : faire plusieurs passes, donner la médiane |
| Énergie | RAPL (`perf stat -e power/energy-pkg/` sous Linux), Scaphandre, CodeCarbon | La plus parlante, mais dépend de la machine |

## 2. Protocole avant/après
1. Fixe l'entrée (même jeu de données, taille n réaliste, et si possible plusieurs n pour montrer la courbe).
2. Fais un échauffement, puis au moins 5 passes. Garde la **médiane** et l'écart.
3. Même machine, même charge, sur secteur.
4. Vérifie que la sortie est **identique** avant/après : c'est la preuve que le comportement est préservé.
5. Note : la commande, le commit, la machine, n, le résultat avant/après et le ratio.

### C# — BenchmarkDotNet
```csharp
[MemoryDiagnoser]
public class ConcatBench {
    [Params(100, 10_000)] public int N;
    [Benchmark(Baseline = true)] public string Avant() { var s = ""; for (int i = 0; i < N; i++) s += i; return s; }
    [Benchmark] public string Apres() { var sb = new StringBuilder(); for (int i = 0; i < N; i++) sb.Append(i); return sb.ToString(); }
}
// dotnet run -c Release
```

### Python
`timeit` / `time.perf_counter` (médiane de plusieurs passes), `tracemalloc` pour le pic mémoire, et `scripts/difftest.py` pour prouver que la sortie est identique.

### Commandes (tous langages)
`hyperfine --warmup 2 "cmd_avant" "cmd_apres"` donne la médiane, l'écart et le ratio.

## 3. Énergie : de la mesure à l'estimation
Si on peut mesurer (Linux + RAPL, Scaphandre, CodeCarbon), on donne directement les joules ou Wh avant/après.
Sinon, on estime :
```
E_exec (Wh) ≈ temps_CPU (s) × P_coeur (W) / 3600
```
`P_coeur` est une **hypothèse** à préciser, par exemple la puissance du processeur divisée par le nombre de cœurs. Donne toujours une fourchette basse/haute.
Pour le réseau : `E ≈ octets × intensité (kWh/Go)`. Les intensités publiées varient d'un ordre de grandeur selon les études : affiche une fourchette et cite la source retenue.

## 4. Coût du skill en tokens → énergie
- **Récupérer les tokens** : `/cost` en fin de session Claude Code, ou en mode non interactif :
  `claude -p "/greenskill-analyser src/" --output-format json`. Le JSON contient `usage` (input, output, cache read/creation), `total_cost_usd` et `num_turns`.
- **Convertir** : `E_skill ≈ tokens_entrée × e_in + tokens_sortie × e_out`. `e_in` et `e_out` (Wh par token) sont des **hypothèses** : les fournisseurs ne publient pas de valeur par token pour chaque modèle. Utilise une fourchette basse/moyenne/haute, sourcée (publications de fournisseurs ou d'organismes indépendants sur l'énergie par requête), et dis-le explicitement. Les tokens lus depuis le cache coûtent beaucoup moins de calcul que les tokens traités à neuf.
- `scripts/rentabilite.py` fait ce calcul, avec les hypothèses modifiables de `scripts/hypotheses.json`.

## 5. Rentabilité
```
gain_par_exécution = E_avant − E_après
N_rentabilité      = E_skill / gain_par_exécution
jours_rentabilité  = N_rentabilité / exécutions_par_jour
```
C'est **la** figure à montrer en restitution : « l'analyse a coûté X tokens (≈ Y Wh, hypothèse). La correction économise Z Wh par exécution. Elle est rentabilisée au bout de N exécutions, soit environ J jours d'usage réel ». Ajoute une ligne de sensibilité avec l'hypothèse la plus pessimiste.

## 6. Comparer au prompt naïf (preuve de sobriété du skill)
Lance la même cible avec le skill, puis avec un prompt naïf (« trouve les problèmes de performance dans src/ »). Compare les tokens, le nombre de problèmes réels trouvés et les faux positifs. Objectif : **moins de tokens et plus de problèmes réels**.
