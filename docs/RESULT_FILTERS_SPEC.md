# Filtres de résultats et skills build defining : spécification

Statut : **implémentée**. Deux ajouts indépendants :

1. des **filtres d'affichage** sur les résultats déjà calculés (aucun recalcul) ;
2. un flag **build defining** par White skill, qui change le score.

## 1. Filtres de résultats

### Principe

Chaque ligne classée garde déjà, pour chaque membre de sa lignée, son costume
(`card_id`) et toutes ses Sparks (`lineage_preview` en local, membres
`fixed_parent` / `candidate` et leur `when_used_as_parent` côté uma.moe).
Le filtre parcourt donc le top N chargé en mémoire : sur un top 200, c'est
instantané. Les rangs affichés restent ceux du classement complet (une ligne
filtrée laisse un trou dans la colonne #).

Les filtres sont des filtres d'affichage, pas des contraintes de recherche :
ils ne voient que le top N gardé. Si plus rien ne passe, le compteur
l'indique et invite à garder plus de résultats ou à retirer un filtre. Les
filtres envoyés à l'API uma.moe (options en ligne) restent des options de
recherche, inchangées.

### Emplacements

Les cinq familles sont ramenées au même modèle (`result_filters.result_slots`) :

| Famille | Membres directs | Ancêtres |
|---|---|---|
| Paires | parent 1, parent 2 | leurs 4 parents (GP) |
| Branches | le parent | ses 2 parents (GP) |
| Futurs GP | le candidat | ses 2 parents |
| uma.moe parents | parent local, parent distant | leurs 4 parents |
| uma.moe GP | GP local, GP distant | leurs 4 parents |

L'origine (local / distant) se lit sur la clé `online` du membre et s'étend
à ses parents.

### Critères

Tous les critères actifs doivent passer (ET).

- **Spark** : au moins N★ d'une Spark nommée (Blue, Pink, White, Race,
  Unique). Portée :
  - *Toute la lignée* : somme sur tous les emplacements de la ligne ;
  - *Une même branche* : un membre direct + ses 2 parents atteignent N★ à eux
    seuls (comme les curseurs uma.moe) ; absent pour branches et futurs GP, où
    c'est la même chose que la somme ;
  - *Une seule copie* : une copie porte N★ à elle seule.
  Un nouveau minimum sur la même Spark et la même portée remplace l'ancien.
- **Costume** : présent ou absent, n'importe où / membres directs /
  ancêtres, et pour uma.moe local / distant / les deux.

### Interface

Une barre compacte au-dessus de chaque table : bouton dépliable « Filtres »,
split chips colorés par catégorie pour chaque critère actif (clic sur le label =
ouvrir le panneau pour ajuster, clic sur `×` = retirer immédiatement), compteur
« X affichés sur N », « Tout effacer ».

Déplier le panneau ouvre un panneau multi-critères en grille 2×2 inspiré
d’uma.moe dont chaque modification s’applique en direct sur la table :

- **Blue Sparks** et **Pink Sparks** : pills cliquables en 1 clic (grisées si
  absentes des résultats chargés), puis stepper `≥ N★`, raccourcis `3★/6★/9★`
  et sélecteur de portée (`Lignée` / `Branche` / `Copie`) ;
- **White / Race / Unique** : filtre rapide par catégorie (`Tous`, `White`,
  `Race`, `Unique`) + recherche des Sparks présentes dans les résultats chargés ;
- **Costumes** : recherche + ajout en `+ Inclure` / `− Exclure`, bascule
  `Inclus`/`Exclu`, emplacement et origine (pour uma.moe).

Les filtres sont mémorisés par famille et réappliqués aux résultats suivants ou
rechargés depuis l’historique.

## 2. Skills build defining

### Besoin

Pour certains skills, il n'y a pas de « trop » : en Front, on veut maximiser
les chances d'avoir Groundwork, et chaque copie supplémentaire compte. Le
modèle White actuel aplatit deux fois :

1. par skill, la probabilité d'héritage passe par une courbe concave
   (P = 1 → 0,73) ;
2. le total White sature (`white_saturation`).

### Règle

Pour un skill flaggé, dans le style concerné :

- la valeur suit le **nombre attendu de procs** (somme sur les porteurs de
  `événements × p_par_événement`), sans courbe ;
- elle **sort de la saturation** : elle est ajoutée au score White avec la
  pente initiale de la saturation (`100 × raw / scale`), donc chaque copie
  vaut autant que la première.

À faible probabilité, un skill flaggé vaut à peu près ce qu'il valait avant
(une copie : 24,87 contre 24,82 dans le test). L'écart apparaît avec les
copies suivantes. Exemple du test (Groundwork 3★, affinité 120) :

| Copies | Sans flag | Avec flag |
|---|---|---|
| 1 | 24,8 | 24,9 |
| 2 | 28,8 | 39,1 |
| 3 | 30,0 | 53,3 |

Le score White peut donc dépasser 100 quand des skills sont flaggés : c'est
voulu, c'est ce qui permet à une lignée plus riche en Groundwork de passer
devant.

Les futurs GP (modèle simple sans probabilités) suivent la même idée : la
contribution d'un skill flaggé est ajoutée sans saturation.

### Configuration

`white_inheritance.build_defining_skills` dans le profil de pondération :
clé de catalogue → liste de styles (`front_runner`, `pace_chaser`,
`late_surger`, `end_closer`) ; liste vide = tous les styles. Vide par défaut.
Réglable dans Pondérations, section « Skills build defining ».

Le flag s'applique partout où le modèle White sert : recherche locale,
uma.moe, Transfer Helper et comparaisons.
