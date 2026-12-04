# Catalogue front web et assets

Côté web, l'essentiel de l'impact vient du **poids transféré** et du **travail imposé aux terminaux des utilisateurs**, multiplié par le nombre de visites. Ces terminaux sont la principale source d'empreinte du numérique, car leur fabrication est très coûteuse : alléger une page aide à prolonger leur durée de vie.

## AST001 — Fichiers statiques lourds (détection par taille)
| Type | Correctif |
|---|---|
| Image PNG/JPG > 200 Ko | redimensionner à la taille affichée, convertir en WebP/AVIF, `srcset` + `sizes` |
| Vidéo | compresser (H.264/H.265/AV1), réduire la résolution, `preload="none"`, ne pas utiliser d'autoplay |
| Police TTF/OTF | WOFF2, sous-ensemble de glyphes (pyftsubset), 1 ou 2 graisses maximum, `font-display: swap` |
| Bundle JS > 500 Ko | code splitting, tree shaking, imports ciblés (voir JS007), supprimer les dépendances mortes |

Commandes utiles : `cwebp -q 75 in.png -o out.webp`, `npx @squoosh/cli`, `ffmpeg -i in.mp4 -vcodec libx264 -crf 28 out.mp4`.

## WEB001 — Images sans chargement différé
- `<img loading="lazy" decoding="async" width="..." height="...">` pour toute image sous la ligne de flottaison. Les dimensions explicites évitent les reflows.

## WEB002 — Vidéo en lecture ou préchargement automatique
- `preload="none"`, une affiche (`poster`) légère, lecture au clic.

## WEB003 — Script bloquant
- `defer` (ordre conservé) ou `async`. Charge les scripts tiers (analytics, chat) à la demande, ou supprime-les.

## WEB004 — Polices et CSS distants
- Auto-héberge les polices (pas de requête vers un tiers, cache maîtrisé), en sous-ensemble WOFF2. Préfère les polices système quand c'est possible (`font-family: system-ui`).

## WEB005 — Animations infinies
- Arrête-les après quelques cycles ; respecte `@media (prefers-reduced-motion: reduce)`. N'anime que `transform` et `opacity`.

## Autres pistes (en revue)
- **Cache HTTP** : `Cache-Control: max-age=31536000, immutable` pour les fichiers versionnés (hash dans le nom), `ETag` pour les API.
- **Compression** : Brotli ou gzip activé côté serveur pour le HTML, le CSS, le JS et le JSON.
- **Pagination ou scroll infini** au lieu de charger toutes les données d'un coup ; payloads API réduits (champs utiles uniquement).
- **Mode sombre** : n'économise de l'énergie que sur les écrans OLED. Ne pas le présenter comme un gain universel.
- **Référentiel** : le RGESN (Référentiel général d'écoconception de services numériques, Arcep/DINUM) et le GreenIT « 115 bonnes pratiques » servent de références pour citer une pratique.

## Mesurer
Lighthouse (poids total, nombre de requêtes, TBT), l'onglet Network (octets transférés), EcoIndex (score et estimation eau/GES par page, à présenter comme une estimation), WebPageTest.
