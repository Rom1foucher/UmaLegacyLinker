# Protection du looping : spécification

Statut : **validée et implémentée** (branche `loop-protection-projects`). Les écarts entre la proposition et le code sont intégrés ci-dessous.

## 1. Objet

Le Transfer Helper ne doit jamais proposer de transférer une copie utile au
looping sans le dire. Les presets figés Front/Pace/Late/End sont remplacés
par des **projets de loop** : les quatre presets UmaLadder, et ceux que
l'utilisateur configure. Plusieurs projets peuvent être protégés en même temps.

ULL reste indépendant de toute application de looping externe. Il ne lit
aucun fichier de projet externe, et n'a aucune notion de « projet en cours ».
Tous les calculs utilisent les lignées que ULL lit déjà (copie + deux parents).

## 2. Comment fonctionne le looping

Le looping consiste à faire passer un ensemble de White Sparks d'une
génération à la suivante, jusqu'à ce que des lignées entières les portent.
Trois règles de jeu le gouvernent :

1. **Acquérir le skill pendant la carrière.** L'inspiration des ancêtres peut
   donner l'indice du skill. Les étoiles des sparks des ancêtres augmentent
   cette chance.
2. **Générer le spark en fin de carrière.** Un skill appris peut devenir une
   White Spark. Selon la règle communautaire, chaque ancêtre qui porte déjà
   ce spark multiplie la probabilité par environ 1,1, sur les 6 ancêtres
   (2 parents et 4 grands-parents). Une copie utilisée comme parent apporte
   donc jusqu'à 3 porteurs : elle-même et ses deux parents.
3. **Reboucler.** Un skill est porté par toute la lignée de l'enfant (enfant,
   parent A, parent B) seulement si les deux parents le portent en propre.
   Les deux parents doivent être des personnages différents. Une lignée d'un
   seul personnage ne peut donc pas se reboucler seule : il faut des
   partenaires.

Ce qu'il faut protéger découle de ces règles :

- les copies dont la lignée porte déjà le plus de skills du projet ;
- les copies qui portent ces skills en propre, car ce sont les seules qui les
  transmettent encore quand elles deviennent grands-parents ;
- des partenaires d'autres personnages.

## 3. Constat sur la référence gelée du 27 novembre 2026

Référence : 246 copies, presets actuels Front/Pace/Late/End actifs
(`Documents/UmaLegacyLinker/baselines/2026-11-27`).

1. **Les presets d'ULL ne correspondent pas aux listes UmaLadder.** Le preset
   Late d'ULL couvre 5 des 8 skills nécessaires. Il manque Racing Spirit:
   Power, Risky Business et Full Throttle. Le preset Front en couvre 4 sur 9.
2. **Le « transfert sûr » ignore le loop.** Cinq copies Tamamo Cross parmi les
   meilleures du loop Late sont en `safe_transfer`. Leur remplaçant fait
   reculer le loop :

   | Copie | Niveau Late (F, N) | Remplaçant | Niveau du remplaçant |
   |---|---|---|---|
   | Tamamo 10 416 | (5, 5), 2ᵉ de la box | Tamamo 11 469 | (4, 5) |
   | Tamamo 10 869 | (4, 5) | Tamamo 12 143 | (2, 2) |
   | Tamamo 11 157 | (4, 5) | Tamamo 12 143 | (2, 2) |
   | Tamamo 11 606 | (4, 4) | Tamamo 11 192 | (3, 4) |
   | Tamamo 10 779 | (4, 4) | Tamamo 10 173 | (3, 3) |

3. **Le plancher des presets protège un seul porteur, au hasard d'une
   égalité.** À présence égale, il ne préfère pas le porteur qui a le skill
   en propre. Le test `test_preset_floor_ignores_a_tied_direct_carrier` fige
   ce comportement.
4. **`carriers_per_skill` ne s'applique qu'aux skills choisis à la main.** Les
   presets retiennent toujours deux branches (test
   `test_preset_branches_ignore_carriers_per_skill`).

### 3.1 Avis d'UmaLadder sur la même box

UmaLadder (page Collection, même jour, mêmes 246 copies) propose 44 copies à
libérer. Ses cibles réunissent les 4 styles et le preset utilisateur
« late slop ». Son avis n'est pas une vérité, mais c'est un deuxième regard
pertinent sur le loop. Sa logique, telle que la page la décrit :

- **Par personnage**, et pour chaque preset, on garde quelques copies : la
  meilleure (skills clés loopés d'abord, puis loopés, étoiles, porteurs), la
  plus loopée, celle qui couvre le plus de skills, et la meilleure sur
  **chaque skill**.
- Une autre copie du même personnage est proposée à la libération quand les
  copies gardées ont chacun de ses skills, avec au moins autant de porteurs.
  Le niveau de certitude dépend du nombre de copies nécessaires pour la
  couvrir : 1 (« Sure »), 2 (« Very likely ») ou 3 et plus (« Likely »).
- Ne sont jamais proposées : les copies verrouillées, la meilleure de chaque
  personnage par score, le top 10 % par score, et toute copie avec un 3★
  bleu, rose ou unique.

Comparaison avec ULL (références gelées) :

| | Copies |
|---|---:|
| Proposées par UmaLadder et transférables dans ULL | 38 |
| Proposées par UmaLadder, gardées par ULL pour la performance (CM, LoH, permanents) | 8 |
| Transférables dans ULL, exclues d'office par UmaLadder (3★, top 10 %, meilleure par score) | 23 |
| Transférables dans ULL, gardées par UmaLadder pour le loop | **33** |

- Sur les 33, **24** sont la meilleure copie de leur personnage sur au moins
  un skill cible. C'est le cas d'Oguri Cap 11 181 sur Pedal to the Metal, et
  de Nakayama Festa 12 934 sur 4 skills.
- Sur les 5 cas Tamamo du §3, UmaLadder garde 10 416, 10 869 et 11 157. Il
  propose 11 606 (« Likely ») et 10 779 (« Sure », couverte par 11 022) à la
  libération.
- Les 8 copies gardées par ULL seul relèvent de la performance en course,
  que UmaLadder ne mesure pas. Ce n'est pas un désaccord sur le loop.

**Ce qu'on en retient pour la spec :**

- Le loop se protège **par personnage**, pas seulement sur les meilleures
  lignées de la collection (voir R2).
- La couverture se juge **skill par skill**, et peut venir de n'importe quelle
  copie gardée, pas seulement du remplaçant choisi pour la performance
  (voir R4).
- Les exclusions d'office d'UmaLadder (3★, top 10 %) ne sont pas reprises :
  elles relèvent du portefeuille de performance d'ULL.

## 4. Modèle

### 4.1 Projet de loop

Un projet a une clé, un libellé, une case « protéger », une liste `needed`
et une liste `nice`. La liste `needed` contient au plus 10 skills, désignés par
leur `catalog_key` ULL, par exemple `racing_spirit_power`.

Les **presets UmaLadder** sont livrés avec l'application, d'après la feuille
communautaire de looping UmaLadder. On peut les modifier et les remettre à
leurs valeurs d'origine, mais pas les supprimer.

| Preset | Needed | Nice |
|---|---|---|
| Front · Front Runner | Racing Spirit: Stamina, Dodging Danger, Prudent Positioning, Ignited Spirit WIT, Groundwork, Tail Held High, Firm Resolve, Mad Dash, Risky Business | — |
| Pace · Pace Chaser | Racing Spirit: Stamina, Racing Spirit: Power, Uma Stan, Nimble Navigator, Tail Held High, Risky Business | Slipstream, Playtime's Over!, Head-On |
| Late · Late Surger | Racing Spirit: Stamina, Racing Spirit: Power, Uma Stan, Nimble Navigator, Pedal to the Metal, Tail Held High, Risky Business, Full Throttle | Slipstream, Playtime's Over!, Slick Surge, 1,500,000 CC |
| End · End Closer | Racing Spirit: Stamina, Racing Spirit: Power, Uma Stan, Nimble Navigator, Tail Held High, Risky Business, Straightaway Spurt | Slipstream, Playtime's Over! |

Les **projets utilisateur** se créent, se dupliquent (depuis un preset ou un
autre projet), se renomment et se suppriment.

### 4.2 Niveau de loop d'une copie

Pour chaque projet protégé dont la liste `needed` contient n skills, on calcule
sur chaque copie un niveau, comparé dans l'ordre lexicographique :

| Composante | Définition | Règle de jeu (§2) |
|---|---|---|
| **F** (loopé) | skills `needed` présents chez les 3 membres (copie, GP1, GP2) | Lignée déjà bouclée : rebouclage (règle 3) |
| **N** (en propre) | skills `needed` portés par la copie elle-même | Transmission comme grand-parent, et condition du rebouclage (règle 3) |
| **C** (porteurs) | somme, sur les skills `needed`, des membres qui les portent (0 à 3n) | Multiplicateur de génération (règle 2) |
| **B** (bonus) | skills `nice` portés en propre | Valeur secondaire |
| **S** (étoiles) | étoiles en propre sur les skills `needed` | Inspiration (règle 1) ; sert seulement à départager |

En cas d'égalité complète, la copie au score en jeu le plus élevé passe
devant, puis le plus petit identifiant. Le **niveau de box** d'un projet est
le meilleur (F, N) de la collection. Seules les copies avec N ≥ 1 entrent dans
les règles R1 à R3.

## 5. Règles de protection

Les règles R1 à R3 et R5 ajoutent au portefeuille une exigence couverte par
**une seule** copie, comme les exigences `loop_*` actuelles. La copie passe en
« à garder » (`keep`), avec une raison qui nomme le projet. Elle n'est pas
`protected` : ce statut reste réservé aux verrous, mémos et identifiants
fournis. R4 ne garde aucune copie : elle limite seulement le verdict
« transfert sûr ».

| Règle | Contenu | Défaut |
|---|---|---|
| **R1 Meilleures lignées** | Pour chaque projet protégé, garder les `frontier_copies` meilleures copies par niveau, tous personnages confondus. | 2 |
| **R2 Personnages et porteurs** | Pour chaque projet protégé : (a) chaque personnage ayant au moins une copie avec N ≥ 1 garde sa meilleure copie par niveau, ce qui assure des partenaires, puisque deux parents doivent être de personnages différents ; (b) chaque skill `needed` garde ses meilleurs porteurs. Ils sont classés par porteurs sur ce skill, puis étoiles en propre, puis niveau. Avec `skill_carrier_scope` à `character` (défaut, le plus sûr), on garde le meilleur de chaque personnage, comme UmaLadder. Avec `box`, on ne garde que les `skill_carriers` meilleurs de toute la box, ce qui libère plus de copies. | `character` |
| **R3 Skills rares** | Pour chaque skill `needed` d'un projet protégé, si au plus `rare_direct_carriers` copies le portent en propre, les garder toutes. | 2 |
| **R4 Remplacement sans perte** | Un remplacement n'est « strict » (`safe_transfer`) que si le remplaçant **couvre le loop skill par skill** : pour chaque skill `needed` de chaque projet protégé, au moins autant de porteurs que la copie. Sinon, la copie peut seulement être `recommended_transfer`. Le panneau nomme alors la copie gardée qui couvre le loop, ou affiche la perte si aucune ne le couvre. | toujours active |
| **R5 Skills manuels** | Inchangée : `carriers_per_skill` porteurs par skill. Le classement devient : en propre, puis présence, puis étoiles en propre, puis score en jeu. | 2 |

Les anciennes exigences `loop_preset` et `loop_floor` disparaissent. R1 et R3
les remplacent.

**Pourquoi R4 compare skill par skill, sans seuil.** « Transfert sûr »
signifie qu'un seul remplaçant ne fait rien perdre. La comparaison par
niveau (F, N) agrégé ne suffit pas : deux copies de même niveau peuvent
porter des skills différents. Une première version de R4 comparait
seulement (F, N) au remplaçant de performance. Elle affichait des pertes
alors qu'une autre copie gardée couvrait déjà le loop. Exemple : Tamamo
10 779 est entièrement couverte par 11 022, comme le dit UmaLadder. R4
ne garde aucune copie : elle change seulement le libellé, et dit qui couvre
le loop.

## 6. Effet mesuré sur la référence (simulation, puis code)

Simulation avec les défauts et les 4 presets UmaLadder protégés (script
`simulate_loop.py`, hors dépôt) :

| | Avant | Après |
|---|---:|---:|
| Copies retenues par la protection du looping | 9 | 98 |
| Transférables qui passent en « à garder » (R1–R3) | — | 23, dont 22 gardées aussi par UmaLadder |
| `safe_transfer` restants | 52 | 38 |
| … dont le remplaçant ne couvre pas le loop (R4 → `recommended_transfer`) | — | 25 |
| … couverts par une autre copie gardée | — | 24 |
| … avec une perte réelle affichée | — | 1 (Tamamo 11 258) |

- Simulation faite avec `frontier_copies = 2`. À 3, Tamamo 10 726 est aussi
  gardée (24 changements), alors qu'UmaLadder la propose à la libération
  (« Very likely »). Le défaut retenu est donc 2.
- Sur les 5 cas du §3, 2 sont gardés (10 416, 10 869). 11 606 et 10 779
  restent transférables, en accord avec UmaLadder. 11 157 aussi reste
  transférable, alors qu'UmaLadder la garde : sa couverture tient
  probablement aux cibles de « late slop », que les 4 presets n'ont pas.
- Les 98 copies retenues sont le total réel de R1 à R3. La plupart étaient
  déjà gardées pour la performance, d'où 23 changements de verdict
  seulement.
- Variantes mesurées pour R2 :
  - meilleure copie par niveau seulement : 7 changements, dont 6 en accord
    avec UmaLadder ;
  - meilleure copie sur chaque skill, en propre seulement : 21 changements,
    dont 19 en accord avec UmaLadder.

  La version retenue (porteurs sur toute la lignée) est la plus proche
  d'UmaLadder.
- Les chiffres définitifs viendront de `scripts/transfer_baseline.py diff`.
  Ils pourront différer un peu de la simulation, qui ne relance pas le
  solveur.

## 7. Configuration

Le bloc `transfer_helper.loop_protection` devient :

```json
"loop_protection": {
  "projects": {
    "umaladder_late": {
      "label": "Late · Late Surger",
      "builtin": true,
      "protect": false,
      "source": "UmaLadder community looping sheet",
      "needed": ["racing_spirit_stamina", "racing_spirit_power", "uma_stan",
                 "nimble_navigator", "pedal_to_the_metal", "tail_held_high",
                 "risky_business", "full_throttle"],
      "nice": ["slipstream", "playtime_s_over", "slick_surge", "1_500_000_cc"]
    }
  },
  "frontier_copies": 2,
  "skill_carriers": 2,
  "skill_carrier_scope": "character",
  "rare_direct_carriers": 2,
  "skills": [],
  "carriers_per_skill": 2
}
```

- `projects` est un objet indexé par clé de projet, pour que les surcharges se
  fusionnent projet par projet. Les presets (`builtin: true`) sont définis
  dans `default_parent_scoring.json`, décochés par défaut.
- L'application garde les choix de l'utilisateur dans `config.json`
  (`transfer_loop_projects`), comme les autres réglages de périmètre. Pour un
  preset, seuls les écarts sont stockés : `protect`, et les listes si elles
  ont été modifiées. Un projet utilisateur est stocké en entier, avec une
  clé `user_…`. Ces surcharges sont fusionnées dans la configuration à
  chaque analyse (`TransferRequest.loop_protection_projects`).
- Validation :
  - libellé non vide, `protect` et `builtin` booléens ;
  - `needed` contient de 1 à 10 skills, et `nice` au plus 10 ;
  - pas de doublon entre `needed` et `nice`.

  Les `catalog_key` ne sont pas vérifiées contre le catalogue, qui peut être
  absent. L'éditeur ne propose que des clés du catalogue.

**Migration** :
- un ancien `presets: ["late", …]` coche `protect` sur le preset UmaLadder
  correspondant ;
- un ancien preset absent de la liste reste décoché ;
- les anciennes clés `presets` et `preset_skills` sont lues une dernière
  fois, puis ignorées ;
- la migration passe par `migrate_scoring_overrides`, comme les autres
  réglages ;
- le magasin de l'UI (`transfer_loop_protection_presets`) migre de la même
  façon. Sur ta configuration, les 4 presets cochés deviennent les 4 projets
  UmaLadder protégés.

## 8. Interface

- **Dialogue « Portée… »** : la ligne des 4 cases Front/Pace/Late/End est
  remplacée par la liste « Projets de loop protégés ». Chaque projet a sa
  case, les presets passent en tête, marqués « UmaLadder », avec leur nombre
  de skills needed. Boutons : Modifier…, Nouveau…, Dupliquer, Supprimer
  (projets utilisateur seulement).
- **Éditeur d'un projet** (dialogue) : nom (figé pour un preset), listes
  `needed` et `nice` côte à côte. Chaque liste reprend le sélecteur de White
  Sparks (recherche, Ajouter, Retirer) avec un compteur plafonné à 10. Un
  bouton « Rétablir le preset » existe pour les presets.
- Reporté : le résumé « Loop protégés : … » à côté du bouton Analyse
  (`protected_summary` existe, mais n'est pas encore affiché), et le
  signalement des skills sans porteur dans la box. Ce signalement demande de
  lire la collection dans le dialogue.
- **Panneau d'explication** :
  - raison de conservation, par exemple « Loop Late : 2ᵉ meilleure lignée
    (5/5) », « Loop Late : meilleure Kawakami Princess (3/4) », « Loop Late : meilleure Oguri Cap sur Pedal to the Metal » ou
    « Loop Front : seule porteuse de Dodging Danger » ;
  - sur une proposition dont le remplaçant ne couvre pas le loop : « Loop
    couvert par Tamamo 11 022 », ou la perte, par exemple « Loop Late :
    Risky Business 3/3 → 2/3 ».
- **Liste et grille** : aucune colonne en plus pour la 1.10. Les niveaux des
  projets protégés apparaissent dans l'infobulle et dans le panneau.
- **Libellés** : ils restent ceux du jeu (anglais) pour les skills. Tout le
  reste passe par l'i18n.

## 9. Rapport

- `format_version` passe à **15**, et `CURRENT_REASON_FORMAT`
  (`ui_qt/pages_transfer.py`) suit. Un rapport 14 ne sert plus à afficher les
  raisons, et l'app demande de relancer l'analyse, comme aujourd'hui pour les
  anciens formats.
- Chaque copie gagne `loop_levels`, sous la forme
  `{project_key: {looped, direct, carriers, nice, stars, maximum}}`, pour les
  projets protégés.
- `metadata.loop_protection` gagne les projets effectifs, le niveau de box de
  chacun et les copies retenues par règle (R1, R2, R3, R5).
- `metadata.loop_protection` garde `retained_copy_count` et
  `additional_retained_copy_count`.
- Une seule nouvelle sorte d'exigence, `loop_project`, avec un champ
  `rule` : `frontier` (R1), `character` et `character_skill` (R2) ou `rare`
  (R3). `loop_skill` (R5) est conservé. Les raisons de conservation
  l'exposent dans `transfer_reason.loop_projects`.
- Les copies transférables ou protégées qui portent un skill de projet
  reçoivent `loop_coverage` (sur la copie et dans `transfer_reason`), sous la
  forme `{covered_by: [copies gardées du même personnage], losses: [{skill_key,
  skill_name, before, after}]}`. Les porteurs sont comptés avant et après
  transfert. La vue de comparaison l'affiche (« Loop couvert par … » ou
  « Perte loop : … »).
- Les sparks « + » (par exemple « Racing Spirit: Stamina + ») ne comptent pas
  comme porteurs. Elles donnent l'indice du skill, mais n'augmentent pas la
  chance de générer le spark (constat d'UmaLadder, repris par WhiteLoop).
- `transfer_report_diff` compare aussi `loop_levels` des copies modifiées.

## 10. Critères d'acceptation

1. Tests unitaires pour le calcul de F, N, C, B et S, et pour l'ordre. Ils
   couvrent un GP manquant, un skill porté seulement par un GP, et une
   collection vide.
2. Tests unitaires pour R1 à R5, y compris :
   - plusieurs copies à égalité de niveau ;
   - un personnage sans copie N ≥ 1 : R2 ne garde rien pour lui ;
   - égalité sur la meilleure copie d'un skill ;
   - plusieurs projets qui retiennent la même copie, sans doublon ;
   - aucun projet protégé : le portefeuille est identique à celui obtenu sans
     protection du looping ;
   - validation des projets : doublons, plus de 10 skills, clés inconnues.
3. Les deux tests de caractérisation du §3 sont remplacés par leurs versions
   corrigées, dans le même patch.
4. Les 5 cas Tamamo du §3 deviennent des tests de non-régression, sur des
   données synthétiques reproduisant leurs niveaux.
5. La migration des anciens réglages (`presets`, magasin UI) est testée.
6. Sur la référence gelée, `transfer_baseline.py diff` :
   - ne signale aucune violation ;
   - n'a aucune copie protégée ou gardée qui devient transférable ;
   - montre Tamamo 10 416 en « à garder » ;
   - ne laisse aucun des 5 cas en `safe_transfer` ;
   - explique chaque verdict modifié par une exigence `loop_*` ou par
     `loop_coverage`.
7. pytest, pyflakes, i18n et layout passent. Le temps d'analyse sur la
   référence n'augmente pas de plus de 5 %, le calcul des niveaux étant
   linéaire.

## 11. Hors périmètre 1.10

- La protection des parents de loop actifs, et toute lecture de fichiers
  d'une application de looping externe.
- La recherche de paires ou de plans de run. ULL protège des copies, il ne
  planifie pas le looping.
- Une colonne « niveau de loop » dans la liste.

## 12. Révision après essai sur l'app (27 novembre 2026)

Premier essai, avec 5 projets protégés (les 4 presets UmaLadder et « late
slop ») : 70 copies à transférer et 176 à garder. C'était trop prudent. Deux
causes, mesurées :

1. **Le meilleur porteur de chaque personnage sur chaque skill** gardait 19
   copies pour cette seule raison. Beaucoup étaient faibles : par exemple
   Vodka 16 939, 0 loopé et 0 en propre, gardée pour Nimble Navigator que
   porte un seul de ses parents. « Portée… » propose désormais « les 2
   meilleurs de la box » (`skill_carrier_scope = box`). Le défaut reste
   l'approche UmaLadder, la plus sûre.
2. **Le portefeuille de course** gardait des copies « meilleures de leur
   costume pour un cas, mais médiocres dans ce cas ». Le seuil absolu était
   54 (80 % de 67,5) et l'utilité minimale 0,78. Une copie à 54,6 face à une
   meilleure de la box à 69,4 passait donc. 62 copies gardées pour la course
   n'atteignaient jamais 90 % de la meilleure copie de la box. « Portée… »
   propose trois niveaux de `competitive_utility_floor`, chacun avec son
   risque : prudent 0,78, intermédiaire 0,85 et strict 0,90 (défaut).

Choix de Romain : **seuil de course strict par défaut**, porteurs de skill
par personnage (prudent) par défaut. Le seuil strict a été validé sur ses
avis : sur les 12 copies qu'il rend transférables, 11 « transférer », 1
incertaine (El Condor Pasa 20 324, à 89 % de la meilleure) et aucune
« garder ». Pages de revue : « Copies libérées au seuil strict » et « Cinq
copies à trancher ».

Mesures sur la référence gelée (4 projets UmaLadder) :

| Réglage | À transférer | À garder |
|---|---:|---:|
| Avant ce chantier | 94 | 152 |
| Projets, porteurs par personnage, seuil 0,78 | 72 | 174 |
| Seuil 0,85 | 76 | 170 |
| Seuil 0,90 | 85 | 161 |
| Prudent (0,78 + meilleur de chaque personnage) | 72 | 174 |
| **Défauts : seuil 0,90 + meilleur porteur de chaque personnage** | **85** | **161** |
| Seuil 0,90 + 2 meilleurs porteurs de la box (le plus libérateur) | 101 | 145 |

Aucune variante ne signale de violation, et Tamamo 10 416 et 10 869 restent
gardées. Avec le réglage le plus libérateur, 40 des 46 copies qu'UmaLadder
propose de libérer sont aussi transférables. 18 copies affichent alors une
perte de loop : ce sont des porteurs plus faibles que les 2 meilleurs de la
box, et leur perte est visible plutôt que bloquante. En mode personnage,
aucune perte n'est affichée.

## 13. Pistes d'amélioration (non retenues pour la 1.10)

- **Aces évalués.** C'est le levier de fond. Une copie est gardée dès qu'elle
  est la meilleure de son costume pour un contexte, un rôle et **un Ace
  précis parmi toutes les variantes viables**. Restreindre les Aces (ceux que
  le joueur entraîne, ou ceux de ses projets et événements) ferait passer
  sous la moitié de copies gardées. Écartée pour l'instant : le choix varie
  beaucoup d'un joueur à l'autre et serait laborieux à tenir à jour. Piste
  possible : déduire les Aces de l'historique d'entraînement plutôt que les
  demander.
- **Spécialistes 3★.** Environ 60 copies portent cette raison. Garder une
  copie par costume et par type de 3★, plutôt qu'une par spark, en
  libérerait une partie.
- **Événements CM/LoH.** Chaque événement ajoute des cas. Une limite plus
  basse par défaut, ou une pondération par date, réduirait les copies gardées
  pour des événements lointains.
- **Valeur absolue au lieu du rang dans le costume.** Juger une copie par
  rapport à la meilleure de toute la box, et plus seulement de son costume,
  avec un écart minimal en points. Le seuil d'utilité n'en est qu'une
  approximation.
- **Résumé et signalements dans l'interface.** Afficher « Loop protégés : … »
  à côté du bouton Analyser, et signaler dans l'éditeur les skills sans
  porteur dans la box.
