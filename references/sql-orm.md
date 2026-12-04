# Catalogue SQL et ORM (tous langages)

La base de données est souvent le premier poste de consommation d'une application métier, par exemple une gestion immobilière : baux, lots, quittances, comptabilité. Un aller-retour évité vaut bien plus qu'une micro-optimisation CPU.

## N+1 (détecté par CS005, JV003, JS011, PY003, PH001)
1 requête pour la liste, puis 1 requête par élément. **Correctif** : une jointure ou un chargement groupé (`IN (...)`), selon l'ORM :

| ORM | Correctif |
|---|---|
| EF Core | `Include`, `Where(ids.Contains)`, projection `Select` |
| Hibernate/JPA | `JOIN FETCH`, `@EntityGraph`, `@BatchSize` |
| Django | `select_related` (FK), `prefetch_related` (M2M / inverse) |
| SQLAlchemy | `joinedload`, `selectinload` |
| Laravel | `with()`, `load()` |
| Doctrine | `JOIN FETCH` (`addSelect`) |
| Prisma / Sequelize | `include`, `where: { id: { in } }` |

## SQL001 — `SELECT *`
- **Pourquoi** : on lit des colonnes inutiles, parfois de gros BLOB ou TEXT, ce qui ajoute des E/S disque, du réseau et de la mémoire applicative, et empêche les index couvrants.
- **Correctif** : liste les colonnes utiles. Côté ORM, fais une projection (DTO, `only()`, `select`).

## SQL002 — `LIKE '%texte'`
- **Pourquoi** : un joker en tête empêche l'usage de l'index B-tree, donc la base parcourt toute la table.
- **Correctif** : un index plein texte (`FULLTEXT`, `tsvector`, trigram `pg_trgm`), ou un joker uniquement en fin (`'texte%'`).

## SQL003 — `ORDER BY RAND()`
- **Correctif** : tire des identifiants aléatoires côté application, ou utilise `TABLESAMPLE`.

## SQL004 — Fonction sur une colonne dans `WHERE`
- `WHERE YEAR(date_signature) = 2024` → `WHERE date_signature >= '2024-01-01' AND date_signature < '2025-01-01'`
- `WHERE LOWER(email) = ?` → une colonne normalisée, ou un index fonctionnel.

## SQL005 — `SELECT` sans filtre ni limite
- **Correctif** : la pagination. Le *keyset* (`WHERE id > :dernier ORDER BY id LIMIT 50`) est plus sobre que `OFFSET` sur les grandes tables.

## Autres pistes (en revue)
- **Index manquants** sur les clés étrangères et les colonnes de filtre ou de tri. Vérifie avec `EXPLAIN` / `EXPLAIN ANALYZE`.
- **COUNT inutile** : `COUNT(*)` pour tester l'existence → `EXISTS` / `LIMIT 1`.
- **Écritures ligne à ligne** dans une boucle → insertion groupée (`INSERT ... VALUES (...), (...)`, `SaveChanges` une seule fois, `bulk_create`, `insert()` en lot).
- **Transactions trop longues ou trop fines** : une transaction par ligne coûte un fsync à chaque fois.
- **Cache de requête** pour les référentiels qui changent peu (types de biens, barèmes).
- **Rapports et exports** : calcule-les en SQL (`GROUP BY`) plutôt que de charger les lignes en mémoire pour agréger côté application.

## Mesurer
Le nombre de requêtes, les lignes lues (`EXPLAIN ANALYZE`, `pg_stat_statements`, logs EF/Hibernate/Django), les octets transférés et le temps total. **Le nombre de requêtes est le meilleur indicateur à montrer en démo**, car il est indiscutable et reproductible.
