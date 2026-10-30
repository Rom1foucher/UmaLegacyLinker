# Badges de rang

Lettres d'Archivo (graisse 800) converties en tracés et centrées sur leur dessin : aucune police à charger.

| Fichier | Thème | Taille d'usage |
| --- | --- | --- |
| rank-X.svg | sombre | 28 px et plus (lettre colorée sur plaque sombre, liseré) |
| rank-X-sm.svg | sombre | moins de 28 px : pastille teintée, lettre pleine sans liseré |
| rank-X-light-sm.svg | clair | 24 px et moins : tableaux, plaques, filtres (pastille teintée, lettre foncée, 4,5:1 minimum) |
| rank-X-light.svg | clair | 28 px et plus : relevés, en-têtes (lettre aux couleurs du jeu, détourée) |

Couleurs relevées sur les captures du jeu ; détail et contrastes dans couleurs.json.

Dans Qt : badges de tableaux à 24 px, relevés à 32 px. La taille logique
choisit la variante ; le DPR ne modifie pas ce choix. Le HTML reçoit une image
haute densité pour éviter d’agrandir le raster SVG intrinsèque de 24 px.
