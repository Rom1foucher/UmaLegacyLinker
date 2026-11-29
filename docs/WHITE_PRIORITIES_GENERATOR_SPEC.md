# Générateur des priorités White par défaut : spécification

Statut : **générateur écrit** (`scripts/generate_white_priorities.py`,
étape 3). Spec validée le 27/11 sauf l'échelle (§ 6) et l'accès (§ 7) ;
voir § 12. Le fichier livré n'est pas encore remplacé.

Objectif : régénérer `resources/default_skill_priorities.json` à partir d'une
photo du Skill Explorer d'uma.moe, avec plus de skills qu'aujourd'hui et une
légère prise en compte de la facilité d'accès. Le schéma v3, le moteur de score
et la fusion des profils utilisateur ne changent pas.

Les chiffres cités viennent de la photo `20261127-2d31174d59824aa1`
(modèle `v5b-wide.v5`, 119 courses, 710 skills) et du catalogue local
`output/skill_condition_catalog.json` (MDB Global du 27 novembre 2026).

## 1. Entrées

| Entrée | Rôle |
|---|---|
| `data/skill_explorer/<date>-<version>.json.gz` | Valeur des skills par course et par style. |
| `skill_condition_catalog.json` (MDB **à jour**) | Correspondance skill id → `catalog_key`, conditions statiques, compte de cartes support. |
| `resources/default_skill_priorities.json` actuel | Valeurs conservées pour les skills exclus ou non modélisés, et base de l'audit avant/après. |
| `resources/default_course_overrides.json` | Historique des conditions des CM, pour les probabilités a priori (§ 5). |

Catalogue régénéré le 27/11/2026 depuis le master.mdb Global courant
(SHA-256 `630158055745…`), avec la correction du lien Spark → skill : les 236
groupes White Spark sont reliés au skill que donne leur effet de hint
(`succession_factor_effect`, type 41). Avant cette correction, les sparks de
scénario *Racing Spirit* étaient décalés d'un skill, et les sparks
*Ignited Spirit: X +* et *Eyes on the Goal* n'avaient aucun skill.

4 clés du fichier actuel restent sans skill : `past_my_limits` (aucune Spark
ne donne ce skill en Global), `dirt_corners`, `dirt_savvy` et
`dirt_straightaways` (aucun groupe de ce nom). Le générateur les recopie
telles quelles (source `manual_unmapped`) et les liste dans l'audit. Il
refuse de tourner si une **autre** clé du fichier actuel disparaît du
catalogue.

## 2. Périmètre des skills

Un skill entre dans le fichier s'il est la variante héritée d'un groupe
White Spark (`white_spark.is_inherited_hint_variant`). Sur le catalogue du
27/11 : 225 skills, dont 224 évalués par l'Explorer (seul *Sympathy* manque).

Chaque skill reçoit une **source**, écrite dans `notes` et dans l'audit :

| Source | Skills | Traitement |
|---|---|---|
| `explorer` | speed, acceleration, other, et stat non conditionnels | Valeur générée (§ 3 à 7). |
| `explorer_conditional` | stat dépendant de la saison, de la météo, du terrain ou de l'heure | Valeur générée × probabilité a priori (§ 5). |
| `manual_excluded` | catégorie `recovery` de l'Explorer (24) | Entrée actuelle recopiée telle quelle (décision : endurance et récupération exclues). |
| `manual_unmodelled` | catégorie `debuff` (34), tout skill sans ligne dans aucune course (*Sympathy*), et *Night Races* (aucune CM n'a d'heure connue) | Entrée actuelle recopiée ; sinon `default_weight`. |
| `manual_unmapped` | les 4 clés sans skill relié (§ 1) | Entrée actuelle recopiée. |

Pourquoi les debuffs restent manuels : l'Explorer mesure le WR ajouté au
build du coureur, et les debuffs y valent presque 0 partout (sauf *Speed Eater*
en Front, 0,97, et *Stamina Eater*, ~0,5). Ce n'est pas la valeur qu'on leur
donne en CM.

Décision : « endurance » = la catégorie `recovery` de l'Explorer seulement
(25 clés sur la première génération).

## 3. Métrique

Pour un skill `k`, un style `y` et une course `c` :

```
v(k, y, c) = max(0, expected)   // WR ajouté au build, × taux de déclenchement
v(k, y, c) = 0                   // si l'Explorer n'a pas de ligne pour k sur c
```

`expected` est le WR « sur l'ensemble des courses » de l'Explorer : le WR
ajouté au build de référence de 20 skills, multiplié par le taux de
déclenchement. Le coût SP n'intervient pas dans le tri (colonne de l'audit).

**Pourquoi multiplier par le taux.** Le WR de l'Explorer (`win`) est mesuré
**quand le skill se déclenche** ; il ne contient pas le taux. La photo le
confirme de deux façons :

- sur une même paire skill × style, le taux varie souvent d'un facteur 3 ou
  plus selon la course, mais le WR ne suit pas : la pente médiane de
  log(WR) en fonction de log(taux) vaut 0,05 sur 579 paires (elle vaudrait 1
  si le taux était déjà inclus) ;
- des skills rares ont un WR élevé : *Super Lucky Seven* donne 8,7 points en
  Pace quand il se déclenche, mais seulement dans 5 % des courses, soit
  0,43 point au total. Sans la multiplication, il serait dans le top 3.

L'Explorer calcule lui-même `expected = win × rate` ; on reprend sa valeur.

**Skills « gated ».** L'Explorer marque 19 skills qui ne rapportent qu'avec un
build préparé pour les déclencher (*Tail Held High*, *Groundwork*, *Racing
Spirit: Wit*, *Rational*, *Shake It Out*, quelques uniques). Leur ligne normale
dépend du build de référence et vaut souvent 0 sur une course (*Tail Held High*
en Front : 43 courses sur 119). Le générateur prend leur valeur « forcée »
(build préparé, `gated.forced`) partout : valeur générique et couche CM.

Les valeurs négatives (18 à 20 skills par style) sont ramenées à 0.

### On n'utilise pas les fichiers de groupe de l'Explorer

Les fichiers `all/all`, `turf/mile`… agrègent par **médiane** sur toutes les
courses du groupe. Un skill valable sur moins de la moitié des courses y vaut
0 : *Mile Corners* (33 courses sur 119), *Tokyo Racecourse* (13), *Productive
Plan*, *Top Pick*… Le générateur agrège donc lui-même les fichiers par course.

## 4. Agrégation par case

Une case = surface × distance (8 cases) × style (4) = 32 valeurs par skill.

```
T(k, s, d, y) = moyenne sur les courses c de la case (s, d) de v(k, y, c)
```

Toutes les courses d'une case pèsent pareil. Une case est **hors champ** pour
`k` si aucune de ses courses n'a de ligne pour `k` : c'est le cas des skills de
distance hors de leur distance. Ces cases ne comptent pas dans l'ajustement
(§ 7), puisque le moteur ULL les met déjà à 0 par incompatibilité mécanique (MDB).

Les skills liés à la course elle-même (sens de rotation, hippodrome) sont
pondérés naturellement par cette moyenne. *Right-Handed* ne vaut que sur les
74 courses à main droite, et *Tokyo Racecourse* que sur les courses de Tokyo.

Petits échantillons : Dirt/Long n'a que 2 courses. Une case de moins de
4 courses est tirée vers sa moyenne par surface :
`T' = (n·T + 4·T_surface) / (n + 4)`.

## 5. Conditions que l'Explorer ne fait pas varier

L'Explorer simule chaque course dans des conditions fixes (terrain Firm,
beau temps, une saison donnée). Résultat :

- *Firm Conditions ○*, *Spring Runner ○* et *Sunny Days ○* sont comptés comme
  toujours actifs (~0,9 sur l'échelle finale) ;
- *Wet Conditions ○*, les autres saisons, *Cloudy/Rainy/Snowy Days ○*, *Night
  Races* et *Muddy* ne se déclenchent que forcés (`forced_courses` > 0), donc
  `expected` = 0.

Pour ces skills (conditions MDB `season`, `weather`, `ground_condition`,
`time`), la valeur générique est :

```
T = win (valeur quand le skill est actif, forcé si besoin) × P(condition)
```

`P(condition)` est la fréquence de la condition dans l'historique des CM de
`default_course_overrides.json` (38 CM, conditions connues pour 31). Par
exemple : terrain Firm 19/31, Spring 11/31, Sunny 18/31.

Le mécanisme existant ne change pas : avec un preset de course, une condition
incompatible met le skill à 0, et une condition satisfaite applique le
plancher « green » du profil de pondération.

Décision validée. Ces skills passent de ~0,03 à 0,35–0,43 pour *Firm
Conditions*, 0,22–0,34 pour *Sunny Days*, *Spring Runner* et *Wet
Conditions*, moins pour les conditions rares (*Snowy Days* : 2 CM sur 31). *Night Races* reste manuel : l'historique des CM ne donne pas
l'heure de course.

## 6. Échelle 0 à 1,35

Normalisation par style, pour que la valeur se lise pareil quel que soit le
style choisi :

```
R(y) = 97e centile de la moyenne des T(k, ·, ·, y) sur les skills `explorer`
p(k, s, d, y) = min(1,35, T / R(y))
```

La moyenne d'un skill ne porte que sur les cases dans son champ : un skill de
distance est comparé sur sa distance. Sur la photo, R ≈ 3,58 (Front),
3,64 (Pace), 4,06 (Late), 3,65 (End) points de WR. Correspondances (Pace) :

| Repère | WR (Pace) | Valeur |
|---|---|---|
| médiane | 1,60 | ~0,44 |
| 75e centile | 2,18 | ~0,60 |
| 90e centile | 2,92 | ~0,80 |
| 97e centile | 3,64 | 1,00 |

Ces chiffres remplacent ceux de la première version de la spec, calculés
avant la correction du lien Spark → skill et sur toutes les cases.

Le résultat reste cohérent avec la convention du schéma : ~0,25 faible,
~0,5 utile, ~0,75 fort, ~1 prioritaire, plus de 1 build defining. Le plafond
de 1,35 tronque quelques valeurs extrêmes, comme *Groundwork* en Front
(7,4 points, soit 2,07 avant plafond).

**Ouvert, à revoir à l'étape 4.** La courbe est un paramètre du générateur
(`linear` par défaut, `sqrt` en variante), comme le centile de référence et
le plafond. L'audit montre les deux courbes côte à côte pour qu'on choisisse
sur des cas concrets.

## 7. Facilité d'accès

**Implémenté le 28/11, en deux parties.**

### Base par style : decks types de l'époque Grand Masters

*Refaite le 29/11 ; remplace les trois niveaux fixes du 28/11.*

`data/skill_access.json` (schéma 2) donne, par `catalog_key`, un multiplicateur
par style. Le générateur multiplie la valeur Explorer de chaque case par celui
de son style, pour les valeurs génériques comme pour la couche CM, et l'écrit
dans les `notes` (« access x F/P/L/E »). Un style absent vaut 1. Le fichier est
produit par `scripts/build_skill_access.py`, dont les entrées restent hors du
dépôt (`build/skill_access_inputs/`).

**Ce que mesure le multiplicateur.** Ce qu'une Spark vaut encore quand le skill
est atteignable sans elle :

```
m = Σ P(état) × r(état)       r(skill inatteignable sans la Spark) = 1
```

Les sources sont indépendantes et la meilleure l'emporte. `m` est la moyenne
sur les decks types du style.

| Source | Probabilité | Reste `r` |
|---|---|---|
| Hint d'entraînement | `1 − (1 − 1/n)^K`, `n` = options de hint de la carte (skills + stats), `K` = 3,2 × (1 + Hint Frequency) | `r(1 + Hint Levels)` |
| Événement aléatoire | 0,5 ÷ nombre d'issues aléatoires | `r(niveau du hint)` |
| Événement en chaîne | 0,88 ÷ nombre d'issues | `r(niveau du hint)` |
| Événement spécial (carte de groupe, amie) | 1 | `r(niveau du hint)` |
| Sortie (`dates`, `dates_random`) | 1 : garantie dès que le joueur fait l'effort | 0,10 |

- **`r(niveau)`** vient des SP économisés : réduction de 10/20/30/35/40 % par
  niveau de hint, et une Spark ajoute +1 à +5 niveaux. Sans hint, `r(0)` =
  0,45 (cas du kit de l'Ace) ; puis Lv1 = 0,38, Lv2 = 0,28, Lv3 = 0,15,
  Lv4 = 0,08, Lv5 = 0.
- **Gold d'une carte** : un hint ou un événement qui donne une Gold compte
  pour son skill blanc, au même niveau.
- **Choix d'événement** : le joueur prend celui qui donne le skill. Les issues
  aléatoires (réussite/échec, « +1/+3 ») sont équiprobables.

**Sources des paramètres.**
- Taux de hint : environ 6,5 % par entraînement × (1 + Hint Frequency), mesuré
  par GameWith sur 1 024 entraînements. Avec environ 50 entraînements par
  carrière, ça donne `K` ≈ 3,2.
- Chaînes : complétion d'environ 69 % par carte, d'après un relevé
  communautaire de 2022. Les blancs sont à l'étape 2, d'où 0,88.
- Événements aléatoires : pas de mesure ; 0,5 est un choix.
- Hints et événements des cartes : GameTora (`hints`, `effects` 17/18 et
  l'`eventData` de chaque page de carte). GameTora montre aussi les cartes JP
  pas encore sorties en Global.

**Decks types.** Guides de decks communautaires pour CM #23 à #26, LoH #1 et #2.
Ils donnent les profils Beginner (beaucoup de SR), Standard et Whale pour chaque
style, plus les decks supplémentaires du guide. Les mentions honorables du style
comptent avec un poids de 0,2, et les cartes sorties pendant la période avec un
poids de 0,1. Ça fait 18 à 21 decks par style.

**Exemples** (F/P/L/E) :

| Skill | Avant (niveau fixe) | Maintenant |
|---|---|---|
| Straightaway Adept | 0,4 | 0,27 / 0,27 / 0,26 / 0,25 |
| Uma Stan, Productive Plan, Countermeasure | 0,4 | ≈ 0,48 (Ancestors dans 56 % des decks) |
| Medium Corners | 0,75 | 0,44 / 0,37 / 0,32 / 0,29 |
| Focus | 0,9 | 0,28 / 0,41 / 0,48 / 0,44 |
| Head-On | 0,9 | 0,70 / 0,44 / 0,57 / 0,56 |
| Corner Adept | 0,75 | 0,62 / 0,59 / 0,52 / 0,61 |
| Early Lead | 1 | 0,41 / 0,77 / 0,87 / 0,83 |
| Tail Held High | 0,9 | 0,88 / 0,90 / 0,85 / 0,72 |

130 skills ont au moins un style sous 0,97.

Le scénario lui-même ne donne pas de White Spark : ses skills propres (bénédictions
et sagesses des trois déesses, *Firm Course Menace*, *In Body and Mind*) sont
des hints de fin de run liés aux niveaux des déesses. Un skill exclu ou non
simulé (récupération, debuff) garde sa valeur manuelle ; son multiplicateur
d'accès ne s'applique pas.

**Limites.**
- La correspondance entre les noms des guides et les cartes exactes (SSR ou SR,
  type) a été validée à la main.
- Plusieurs hints d'un même skill ne cumulent pas leurs niveaux : seul le
  meilleur compte.
- Les decks sont ceux d'un scénario. Il faut les refaire au scénario suivant,
  ou quand GM sortira en Global.

### Kit de l'Ace sélectionné (moteur)

Optionnel, réglé par `ace_kit` dans le profil de score (activé par défaut) et
appliqué à la recherche de lignée, locale et uma.moe (pas au Transfer Helper,
qui n'a pas d'Ace). Une White Spark dont le skill blanc exact est dans le kit
de la carte de l'Ace (`available_skill_set`) est multipliée par
`kit_multiplier` = 0,4, qu'il soit initial (`need_rank` 0) ou d'éveil (2 à 5).

Ces skills sont achetables pendant le run sans la Spark, qui fait surtout
économiser des points. Une Gold du kit ne compte pas : elle demande encore son
skill blanc. Le classement liste les skills modulés dans
`profile.ace_kit_weight_modulation`.

## 8. Écriture dans le schéma v3

Le moteur résout une case par : `base`, puis **moyenne** des dimensions
`surface`, `distance` et `style` présentes, puis règles `profiles` dans
l'ordre, puis plafond. Le générateur part de la matrice cible `p_final`
(32 cases, moins les cases hors champ) :

1. **Skill plat** (écart max − min < 0,08 sur les cases du champ) : `base`
   seule, égale à la moyenne.
2. **Sinon**, ajustement additif par moindres carrés : on cherche `surface[s]`,
   `distance[d]` et `style[y]` tels que `(surface[s] + distance[d] + style[y]) / 3`
   approche `p_final`. Chaque dimension est bornée à ≥ 0,01, puisqu'un 0
   annulerait toute la case. `base` reçoit la moyenne, comme valeur de
   secours.
3. **Résidus** : une case où l'écart entre la valeur résolue et la cible
   dépasse 0,10 en absolu **et** 20 % en relatif reçoit une règle
   `profiles` de type `override`, en regroupant dans une même règle les cases
   qui ont la même valeur arrondie.
4. **Vrais zéros** : un style où le skill ne vaut rien (*Head-On* hors Pace,
   par exemple) reçoit une règle `override` à 0 plutôt qu'une dimension à 0.
   Une case hors champ que le moteur ne met **pas** à 0 lui-même (un skill
   d'hippodrome sur une distance que cet hippodrome n'a pas) est traitée
   comme un vrai zéro.

Les dimensions ne sont pas plafonnées : pour retrouver 1,35 en Front avec
une petite valeur de surface, *Groundwork* reçoit `front_runner: 2.59`. C'est
correct pour le moteur (plafond après la moyenne), mais peu lisible ; la mini
interface (étape 5) devra afficher la valeur résolue par case.

Toutes les valeurs sont arrondies à 0,01. `notes` donne la source et les
chiffres clés, par exemple :
`[explorer] Skill Explorer 2026-11-27, pts F 7.43 / P 3.84 / L 1.91 / E 1.60; support hints 14.`
Les skills recopiés gardent leur note, précédée de leur source.

Métadonnées du fichier : version et date de la photo, modèle de l'Explorer,
MDB du catalogue (SHA-256), paramètres, R(y), scénario d'accès, nombre de
skills par source. Elles sont dans la clé racine `generator`, que le
validateur et le moteur ignorent.

## 9. Audit généré

`audit.md` et `audit.csv` à côté du JSON, non livrés dans l'exe. Les
valeurs sont des moyennes par style sur les cases que le moteur ne met pas
à 0, résolues par le moteur lui-même (`_profile_weight`) :

- top 25 par style : avant, après, après avec la courbe racine, points,
  taux de déclenchement, cartes support ;
- les 50 plus gros écarts avant/après ;
- skills de condition et leur fréquence en CM ;
- candidats à un niveau d'accès (12 cartes support ou plus), sans effet ;
- skills gardés à la main, avec la raison ;
- contrôle de l'ajustement (écart max entre valeur résolue et cible).

Le coût SP n'est pas dans le catalogue ; il n'est pas affiché.

## 10. Premiers écarts visibles (à arbitrer à l'étape 4)

Première génération (courbe linéaire, sans accès). Valeurs moyennes Front /
Pace / Late / End, « - » quand le style est incompatible.

| Skill | Actuel | Généré | Commentaire |
|---|---|---|---|
| Groundwork | 1,05 / 0,38 / 0,10 / 0,06 | 1,30 / 1,00 / 0,47 / 0,47 | Valorisé pour tous les styles. |
| Uma Stan | 0,18 / 0,55 / 0,64 / 0,68 | 0,31 / 0,92 / 0,83 / 0,98 | Plus haut ; à revoir avec l'accès Grand Masters. |
| Restraint | 0,42 | 0,76 / 0,66 / 0,51 / 0,52 | Plus haut. |
| *X* Savvy (par style) | 0,14 à 0,18 | 0,30 à 0,44 dans son style | Plus haut. |
| Productive Plan | 0,60 / 0,60 / 0 / 0 | 0,95 / 0,64 / 0,21 / 0,17 | Plus haut en Front. |
| Gap Closer | 0 / 0,39 / 0,64 / 0,66 | 0,04 / 0,22 / 0,29 / 0,34 | Nettement plus bas. |
| Dodging Danger | 0,80 (Front) | 0,44 (Front) | Plus bas. |
| Prudent Positioning | 0,94 / 0,26 / 0,08 / 0,06 | 0,44 / 0,42 / 0,34 / 0,28 | Plus homogène, plus bas en Front. |
| Thunderbolt Step, Meticulous Measures | 0,02 (absents) | 0,8 à 1,0 | Nouveaux skills, absents du fichier actuel. |
| Firm Conditions | 0,04 | 0,35 à 0,43 | Condition × 19/31 CM. |

## 11. Couche par CM (étape 7)

Implémentée dans le générateur ; sortie
`build/white_priorities/<photo>/default_course_overrides.json`.

- **Course** : la course Explorer de même hippodrome, distance et surface que
  le preset (`track_id` lu dans les skills « *X* Racecourse » du MDB, alias
  `Ooi` → `Oi`). 35 CM sur 38 sont couvertes ; Longchamp et les deux
  « unknown racetrack » gardent la valeur générique.
- **Valeur** : même formule (§ 3) et même échelle (§ 6) que le générique, sur
  la course seule, par style. Skills de condition : valeur quand actif si la
  CM remplit la condition, 0 sinon ; probabilité a priori si la CM n'a pas
  de conditions connues (CM9 à CM15). Ajustements experts de portée `all`
  appliqués (§ 15).
- **Règles** : `override` par style, écrite seulement si elle s'écarte d'au
  moins 0,05 du générique, et toujours pour les green skills. Les anciennes
  règles manuelles des CM couvertes sont remplacées (11 au total, CM9 à
  CM16). La source est écrite une fois par preset (`skill_rules_source`).
- **Moteur** : une règle exacte du preset prime sur les valeurs fixes des
  green skills (`course_conditions` du profil structurel), qui ne servent
  plus que pour les greens sans règle.
- **Taille** : environ 3 900 règles, 820 Ko, une ligne par skill.

## 12. Décisions

| # | Décision | Statut |
|---|---|---|
| 1 | Métrique `expected` (WR × taux), coût SP en colonne seulement | validée (§ 3 explique pourquoi le taux n'est pas déjà dans le WR) |
| 2 | Exclusion « endurance » = catégorie récupération de l'Explorer (§ 2) | validée |
| 3 | Debuffs et skills sans ligne recopiés depuis le fichier actuel | validée |
| 4 | Conditions : WR × fréquence dans l'historique des CM (§ 5) | validée |
| 5 | Échelle linéaire, 97e centile = 1,0, plafond 1,35 (§ 6) | **ouverte**, paramètre du générateur, à revoir sur l'audit |
| 6 | Accès (§ 7) | validée le 29/11 : multiplicateur par style tiré des decks types (hints, événements, sorties, golds) |
| 7 | Seuils : skill plat < 0,08 ; résidu > 0,10 et > 20 % (§ 8) | validée |
| 8 | Toutes les courses de l'Explorer pèsent pareil | validée |
| 9 | Couche CM : données de la course exacte, par style (§ 11) | validée, implémentée |

## 13. Points de vigilance

1. **Copie complète du fichier de priorités.** Si `skill_priorities_custom.json`
   est une copie complète du fichier par défaut, elle masque toutes les
   nouvelles valeurs générées. La mini interface (étape 5) doit n'enregistrer
   que les différences, et l'application doit signaler une copie complète
   ancienne (par exemple via la version de la photo dans les métadonnées).
2. **Skills d'or.** Un skill blanc qui est le prérequis d'un skill d'or rend
   l'achat de l'or moins cher quand il a un hint. L'Explorer ne mesure que
   le skill blanc. À regarder sur l'audit de l'étape 4 : un bonus pour ces
   skills, ou rien si l'écart est faible.
3. **Build de référence.** Les valeurs sont des gains marginaux par rapport au
   build de 20 skills de l'Explorer, avec ses stats fixes. Contrôle fait : les
   skills qui sont dans ce build ne sont pas désavantagés (WR médian 3,45
   contre 1,53 pour les autres).
4. **Nouvelle photo.** À chaque gros changement du jeu (Grand Masters,
   nouveaux skills), on reprend une photo et on régénère. L'audit avant/après
   sert de garde-fou ; la table d'accès et les exclusions restent stables.

## 14. Utilisation

```powershell
py scripts/generate_white_priorities.py
```

Options : `--snapshot`, `--catalog` (par défaut `output/skill_condition_catalog.json`,
à régénérer depuis le MDB courant), `--current`, `--courses`, `--access`,
`--curve linear|sqrt`, `--percentile`, `--cap`, `--out`.

Sortie : `build/white_priorities/<photo>/default_skill_priorities.json`,
`audit.md` et `audit.csv`. Le fichier livré
`resources/default_skill_priorities.json` n'est remplacé qu'après la revue de
l'étape 4. Tests : `tests/test_white_priorities_generator.py`.

## 15. Revue de l'étape 4 : décisions du 28/11

### Architecture en trois couches

Les réglages CM19–CM22 du fichier actuel ne sont pas repris : ils visaient
quatre CM proches et devaient être retravaillés.

1. **Valeur générique** : le fichier par défaut généré, par Surface × Distance
   × style. Aucun réglage CM, aucun accès.
2. **Valeur CM** : quand une CM est choisie, la valeur de sa course exacte,
   par style, remplace la valeur générique et fait foi (étape 7, presets).
3. **Accessibilité**, appliquée par le moteur après 1 et 2 :
   - une base statique légère, livrée avec l'app : skills garantis par le
     scénario (Grand Masters + Ancestor : *Uma Stan*), petite réduction pour
     les hints des cartes très populaires ;
   - en option, le kit de l'ace choisi (`available_skill_set` du MDB : skills
     innés au rang 0, d'éveil aux rangs 2 à 5) : la Spark d'un skill du kit ne
     fait que réduire son coût, donc sa valeur baisse ; plus pour un skill
     inné que pour un skill d'éveil 4 ou 5 ;
   - les hints des events de l'ace : à étudier plus tard ;
   - la saisie du deck de l'ace est une feature à part, hors partie 4.

Les multiplicateurs seront choisis sur l'audit.

### Ajustements experts

`data/white_priority_adjustments.json` corrige la valeur Explorer avant
l'ajustement au schéma v3. Chaque règle a une opération (`override`, `floor`,
`cap`, `multiplier`), une raison, et une portée : `all` s'applique aussi aux
valeurs CM, `generic` seulement aux valeurs génériques.

| Skill | Règle | Raison |
|---|---|---|
| Groundwork | Late/End plafonné à 0,12 (`all`) | Les parents Late/End ne le portent jamais et on ne le cherche pas pour ces styles. |
| Prudent Positioning | Front ≥ 0,85 (`generic`) | Cible de loop recherchée en Front ; la valeur CM reste exacte car la performance dépend de la course. |
| Dodging Danger | Front ≥ 0,75 (`generic`) | Idem. |
| Lone Wolf | × 0,5 (`all`) | Dépend du lobby ; utile mais jamais recherché. |
| Long Shot, Risk-Taker | × 0,5 (`all`) | Dépendent de la popularité, difficile à contrôler. |
| Competitive Spirit | × 0,5 (`all`) | Dépend du nombre de coureurs du même style dans le lobby. |
| Racing Spirit: Mood | plafonné à 0,6 (`all`) | Un peu surestimé et très rare (Sparks de scénario uniquement) : il ne doit pas porter un classement à lui seul. |
| Full Throttle | Late Medium ≥ 0,50, Long ≥ 0,45 (`all`) | Biais endurance de l'Explorer (≈ −4 pts en Long). Le coût d'endurance est réel, surtout avec Claw Forward / Risky Business : un peu sous le Mile, mais pas zéro. |

### Biais endurance de l'Explorer

La photo du 27/11 pénalise fortement les skills qui coûtent de l'endurance en
Medium et en Long (Full Throttle −4 pts en Long, Mad Dash −20). Les points
négatifs sont ramenés à 0 avant la mise à l'échelle. L'auteur de l'Explorer
annonce une correction pour la version du 1er décembre : refaire une photo
après cette date, puis revoir Full Throttle, Mad Dash, Second Wind et Racing
Spirit: Stamina, et supprimer le plancher de Full Throttle s'il n'est plus utile.

### Valeurs Explorer conservées

- **Green skills** (Right-Handed, Firm Conditions, Racecourse…) : très utiles
  et recherchés ; leur facilité d'obtention était surestimée. Valeur Explorer.
- **Gap Closer** et **Highlander** : l'ancien fichier les surestimait.
- **Restraint** : valeur Explorer, mais Spark rare (Sparks uniquement). À
  surveiller : vérifier qu'il ne domine pas les classements à lui seul.
  *Racing Spirit: Mood* était dans ce cas ; il est désormais plafonné (voir
  ci-dessus).

### Mesure sur la recherche de lignée (28/11)

Box gelée, 8 profils types (CM23 Front/Late, CM24 Pace/End, CM25 Late, LoH2
Pace, Long Late et Medium Pace génériques), ancien fichier contre nouveau :
7 à 8 des 10 meilleurs parents restent, 15 à 17 des 20 premiers, 3 à 8 des
10 meilleures paires. Les greens, Playtime's Over, Nimble Navigator et Tail Held
High pèsent le plus ; Slipstream, Ramp Up et Full Throttle reculent. La part du
white augmente sur plusieurs profils (CM24 Pace 55 → 75) : à reprendre avec la
question de l'échelle, laissée pour plus tard. Le Transfer Helper change le
verdict de 16 copies, surtout des échanges entre copies de Tamamo Cross ;
T.M. Opera O perd la protection de Straight Descent (Pace Medium 0,92 → 0,31).
