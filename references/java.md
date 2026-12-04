# Catalogue Java (JPA/Hibernate, Spring, streams)

## JV001 — Concaténation de `String` dans une boucle
- **Correctif** : `StringBuilder` (dimensionné si possible), `String.join`, `Collectors.joining`. Le compilateur n'optimise qu'**une** expression, pas une accumulation dans une boucle.

## JV002 — Regex dans une boucle
- **Pourquoi** : `String.matches`, `replaceAll` et `split` (avec plus d'un caractère) compilent un `Pattern` à **chaque appel**.
- **Correctif** : `private static final Pattern P = Pattern.compile("...");` puis `P.matcher(s).matches()`.

## JV003 — Accès base de données dans une boucle (N+1)
- **Correctif** : `repository.findAllById(ids)`, `JOIN FETCH` dans le JPQL, `@EntityGraph`, `@BatchSize` / `hibernate.default_batch_fetch_size`.
- **Attention** : les associations `@OneToMany` / `@ManyToOne(fetch = LAZY)` parcourues dans une boucle font un N+1 caché.
- **Mesurer** : `spring.jpa.properties.hibernate.generate_statistics=true`, ou des logs SQL avec compteur.

## JV004 — Client HTTP créé ou appelé dans une boucle
- **Correctif** : un `HttpClient` / `RestTemplate` / `WebClient` unique (bean), et des appels groupés.

## CS010 (partagé) — `List.contains` / `indexOf` dans une boucle
- **Correctif** : `new HashSet<>(liste)` avant la boucle.

## Autres pistes (en revue)
- **Autoboxing** : `List<Integer>` dans les calculs intensifs. Utilise `int[]`, `IntStream`.
- **Streams** : `.stream()` répété sur la même collection dans une boucle ; `collect(toList())` juste pour faire un `size()`.
- **Exceptions comme contrôle de flux.**
- **Logs** : `log.debug("..." + x)` construit la chaîne même désactivé. Utilise `log.debug("{}", x)`.

## Mesurer en Java
JMH pour les micro-benchmarks, JFR / async-profiler, les statistiques Hibernate.
