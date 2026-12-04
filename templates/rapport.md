# Rapport GreenSkill — <cible>

**Date** : <date> · **Commit / version** : <hash> · **Mode** : analyse | correction
**Périmètre** : <fichiers / dossiers> · **Contexte d'exécution** : <API web, traitement par lot, front…>
**Pré-scan** : <n fichiers>, <n lignes>, <n candidats> → <n confirmés>, <n écartés>

## Problèmes confirmés

| # | Emplacement | Règle | Ressource | Impact | Confiance | Risque | Correctif proposé | Gain |
|---|---|---|---|---|---|---|---|---|
| 1 | `src/x.cs:42` | CS005 N+1 | BDD+réseau | fort | haute | faible | `Where(ids.Contains)` + dictionnaire | mesuré : 1001 → 2 requêtes, −87 % de temps |

## Top 3 des corrections (meilleur rapport gain/risque)
1. …
2. …
3. …

## Corrections appliquées (mode correction)
| # | Fichier | Tests | Avant | Après | Ratio |
|---|---|---|---|---|---|

## Faux positifs écartés
- `src/y.py:10` PY008 : `ids` est déjà un `set`.

## Coût de l'analyse
Tokens : entrée <…> (dont cache <…>), sortie <…> · tours : <…> · rentabilité : `scripts/rentabilite.py`.
