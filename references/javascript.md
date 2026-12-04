# Catalogue JavaScript / TypeScript (Node, navigateur, React/Vue)

## JS001 — Appel réseau dans une boucle
- **Pourquoi** : chaque itération déclenche une requête HTTP complète (en-têtes, TLS, sérialisation, réveil de la radio sur mobile) côté client **et** côté serveur.
- **Correctif** :
```js
// Avant
for (const id of ids) { const r = await fetch(`/api/biens/${id}`); biens.push(await r.json()); }
// Après : un endpoint groupé
const biens = await (await fetch(`/api/biens?ids=${ids.join(",")}`)).json();
```
S'il n'existe pas d'endpoint groupé, crée-le côté serveur : c'est la vraie correction. À défaut, utilise un cache (`Map` mémoïsée) ou `Promise.all` avec une concurrence bornée (p-limit). Promise.all réduit la latence, mais pas le nombre de requêtes.

## JS002 — `await` séquentiel dans une boucle
- **Correctif** : si les appels sont indépendants, regroupe-les (voir JS001). `Promise.all` réduit la durée, mais pas l'énergie consommée par les appels.
- **Attention** : rejette le candidat si l'ordre ou la limitation de débit (rate limit) est volontaire.

## JS003 — `setInterval` (polling)
- **Pourquoi** : la page réveille le CPU et la radio en permanence, même quand rien ne change ou que l'onglet est caché.
- **Correctif** : SSE ou WebSocket pour les données « temps réel ». Sinon, suspends le polling quand `document.hidden`, augmente l'intervalle et utilise des requêtes conditionnelles (`ETag` / `If-None-Match`, réponse 304).

## JS004 — `JSON.parse(JSON.stringify(x))`
- **Correctif** : `structuredClone(x)`. Encore mieux, vérifie si un clone est vraiment nécessaire : un spread superficiel suffit souvent.

## JS005 — `find` / `includes` / `filter` dans une boucle (O(n²))
```js
// Avant
commandes.forEach(c => c.client = clients.find(cl => cl.id === c.clientId));
// Après
const parId = new Map(clients.map(cl => [cl.id, cl]));
commandes.forEach(c => c.client = parId.get(c.clientId));
```
- **Attention** : rejette le candidat sur une petite collection constante (moins de 20 éléments).

## JS006 — Requête DOM dans une boucle
- **Correctif** : récupère l'élément une fois avant la boucle. Pour les mises à jour multiples, utilise `DocumentFragment` ou regroupe les lectures et les écritures, pour éviter le layout thrashing.

## JS007 — Import d'une bibliothèque entière
- **Pourquoi** : `import _ from "lodash"` embarque tout lodash (~70 Ko minifié), qui est téléchargé, parsé et compilé sur chaque appareil.
- **Correctif** : `import debounce from "lodash/debounce"` ou une API native. Remplace `moment` par `Intl.DateTimeFormat`, `date-fns` en imports ciblés ou `dayjs`. Pour les icônes, importe chaque icône séparément.
- **Mesurer** : la taille du bundle avant/après (`vite build`, puis `source-map-explorer`, `webpack-bundle-analyzer`).

## JS008 — Spread / concat dans une boucle (O(n²))
```js
// Avant
let res = []; for (const x of xs) res = [...res, f(x)];
const index = items.reduce((acc, it) => ({ ...acc, [it.id]: it }), {});
// Après
const res = xs.map(f);
const index = Object.fromEntries(items.map(it => [it.id, it]));
```

## JS009 — `new RegExp` dans une boucle
- **Correctif** : crée l'expression une seule fois, hors de la boucle (attention au drapeau `g` et à `lastIndex`).

## JS010 — E/S synchrones Node
- **Correctif** : `fs/promises`, les streams (`createReadStream`) pour les gros fichiers. Ne bloque jamais la boucle d'événements d'un serveur.

## JS011 — Requête base de données dans une boucle (N+1)
- **Correctif** : Prisma `findMany({ where: { id: { in: ids } } })` ou `include`. Sequelize `findAll({ where: { id: ids } })` ou `include`. Mongo `$in`, ou `aggregate` avec `$lookup`.

## JS012 — `console.log` dans une boucle
- **Correctif** : agrège les messages, ou utilise un logger avec des niveaux, désactivé en production.

## JS013 — Boucle caractère par caractère
- **Signe** : `for (let i = 0; i < s.length; i++)` avec `s[i] === '['` ou `s.charCodeAt(i)`.
- **Pourquoi** : les moteurs JIT rendent ce code correct sur un appel isolé. Mais s'il est relancé à chaque modification du texte (après chaque remplacement), le coût devient O(k·n).
- **Correctif** : `s.matchAll(/[\[\]]/g)`, `indexOf` en boucle depuis la dernière position, `split`. Surtout, éviter le recalcul complet à chaque modification.

## JS014 — File vidée par la tête (`while (q.length) q.shift()`)
- **Pourquoi** : `shift()` décale tout le tableau, donc O(n) par appel et O(n²) pour vider la file.
- **Correctif** : un index de lecture (`for (let i = 0; i < q.length; i++)`, ou `head++`), ou une vraie file (deque circulaire). Mesurer d'abord : en dessous de quelques milliers d'éléments, c'est souvent négligeable.

## React / Vue (en revue, pas de regex fiable)
- **Re-renders** : des objets et fonctions créés à chaque rendu et passés en props (utilise `useMemo` / `useCallback` seulement si c'est mesuré), un état trop haut dans l'arbre, un `useEffect` sans tableau de dépendances (il s'exécute à chaque rendu) ou qui fait un fetch en boucle.
- **Longues listes** : utilise la virtualisation (react-window, vue-virtual-scroller) au-delà de quelques centaines de lignes.
- **Calcul coûteux à chaque rendu** : utilise `useMemo` ou `computed` (Vue).
- **Images** : voir `web-assets.md`.
- **Code splitting** : `React.lazy` / `import()` dynamique pour les routes rarement visitées.

## Mesurer en JS
`node --cpu-prof`, `performance.now()` en micro-benchmark (avec échauffement et plusieurs passes), `hyperfine "node script.js"`. Côté navigateur : Lighthouse (poids de la page, TBT), l'onglet Performance et le nombre et le poids des requêtes dans l'onglet Network.
