# Étude LoH pour le Transfer Helper

Étude du 5 novembre 2026, complétée par l’intégration du périmètre compétitif commun.

État actuel : 15 presets LoH ont été ajoutés depuis les conditions des annonces JP correspondantes, consultées via les endpoints publics `https://umapyoi.net/api/v1/news/<id>`. Leurs dates Global viennent de la timeline uma.moe et restent estimées. L’option « prochains événements compétitifs » fusionne CM et LoH par date avec un plafond commun. Les lignes ci-dessous conservent le diagnostic initial et les limites du modèle ; la probabilité d’arrivée à douze partantes n’est pas simulée.

## Ce qui distingue les LoH

Le Main Stage utilise une équipe de trois Umas contre une autre équipe de trois, avec six NPC : douze partantes. Les positions des trois membres rapportent des points. La régularité de toute l’équipe compte donc ; la valeur d’un skill ne se résume pas à la probabilité qu’une seule Uma gagne.

L’Extra Stage reste à douze partantes, mais réunit quatre équipes de joueurs. Il faut distinguer ce contexte du Main Stage avec ses NPC.

La piste, la distance, la surface, le sens, la saison et l’heure définissent l’événement. La météo et l’état du terrain peuvent être aléatoires, notamment par série de cinq courses du Main Stage. Les Hero Skills et les objets ajoutent des conditions temporaires : leur disponibilité ne doit pas être supposée permanente dans un score d’héritage.

Sources : [présentation officielle Cygames](https://umamusume.jp/contents/game/raceevent?t=2), [FAQ officielle](https://support.umamusume.jp/faq/), [description du format par GameTora](https://gametora.com/umamusume/events/league-of-heroes).

## Constat dans le projet et la base locale

Avant l’intégration, le catalogue fourni ne contenait que des CM et Team Trials. La construction des contextes sélectionnait explicitement ces deux familles ; le calendrier commun et le périmètre `upcoming_loh` sont maintenant branchés dans le Helper.

La base Global configurée a été ouverte en lecture seule. Les seize tables `heroes_*` sont présentes et toutes vides au moment de cette étude. Leur existence ne confirme donc aucune édition ou date Global.

Tables utiles lorsque les données seront renseignées :

- `heroes_data` : identifiant d’édition, début et fin, paramètres de tickets et de jauge.
- `heroes_stage_schedule` : édition, étape, sous-étape, nombre de courses, début et fin.
- `heroes_race_condition` : édition, étape, `race_instance_id`, saison, météo, état du terrain.
- `heroes_league_score` : points par rang de ligue et place à l’arrivée.
- `heroes_race_mob_npc` : caractéristiques des NPC.
- `heroes_skill` et `heroes_skill_item` : Hero Skills et objets associés.

Jointure à utiliser pour résoudre la piste : `heroes_race_condition.race_instance_id` vers `race_instance.id`, puis `race_instance.race_id` vers `race.id`, puis `race.course_set` vers `race_course_set.id`. Cette dernière table fournit la piste, la distance, la surface et le sens. Les tables de courses existent déjà ; la jointure LoH devra être vérifiée sur des lignes réelles quand elles seront disponibles.

## Source complémentaire : timeline uma.moe

La [timeline Global d’uma.moe](https://uma.moe/timeline) a été vérifiée dans son interface JavaScript le 5 novembre 2026. Une recherche « League of Heroes » affiche 15 événements. La première entrée affiche le 22–28 janvier 2027 ; sa fiche est explicitement marquée « Predicted », « Extrapolated » et « 64% DATE FIT ». Ce dernier indicateur est celui du modèle du site, pas une probabilité officielle de publication.

La fiche consultée ne donne pas de piste, distance ou conditions de course structurées. Son texte descriptif reprend une annonce japonaise historique, avec une date de mai ; cette date ne doit pas être confondue avec l’estimation Global de janvier.

Cette timeline permet donc d’anticiper une sélection d’éditions malgré les tables Global locales encore vides. Conserver séparément la source du calendrier et la source des conditions de course. Afficher le statut « estimé » dans le Helper, avec la date de collecte, et donner priorité aux annonces Global ou aux données Global confirmées lorsqu’elles deviennent disponibles. Le fichier public est maintenant identifié : `https://uma.moe/resources/manifest.json` référence `banner_timeline.json.gz` dans une arborescence versionnée. Il contient des dates Global, les identifiants d’événements, les dates JP sources et `is_confirmed`. Le script `scripts/update_cm_calendar.py` utilise ce manifest pour actualiser les CM. La récupération HTTP a fonctionné avec un identifiant de client explicite ; certains autres chemins ou requêtes sans cet en-tête renvoient 403. Aucun accès connecté ni clé API n’a été nécessaire.

## Limites du calcul actuel

Les priorités White sont principalement manuelles par surface, distance et style, avec corrections propres aux presets de course. Le catalogue reconnaît les conditions de position (`order`, `order_rate`, etc.), mais le calcul ne simule pas leur probabilité d’activation dans un peloton de douze avec six NPC.

Une simple copie des poids d’un CM ne constituerait donc pas une pondération LoH validée. Ajouter des presets permettrait une couverture d’héritage pour la piste, sans transformer le Helper en simulateur du score LoH.

La météo aléatoire ne doit pas être remplacée par Sunny/Firm. Ne pas utiliser une valeur sentinelle telle que zéro sans vérifier sa signification dans les données : le filtre actuel pourrait la traiter comme une condition réelle et exclure des skills. Les conditions non fixées doivent rester explicitement inconnues/variables ; leur probabilité n’est pas calculée aujourd’hui.

## Intégration proposée

1. Ajouter une famille LoH distincte des CM, avec édition, région, piste et source de chaque condition.
2. Sélectionner les prochaines éditions depuis les données Global lorsqu’elles sont disponibles ; utiliser la timeline uma.moe comme source prévisionnelle complémentaire. Séparer dates Global confirmées, estimations uma.moe, dates inconnues et archives japonaises. Ne pas convertir nous-mêmes une date JP en date Global par décalage supposé.
3. Ajouter une option LoH indépendante dans le périmètre, puis la propager aux requêtes, au calendrier de fraîcheur, aux rapports et au rechargement.
4. Donner à chaque contexte une clé comprenant la famille, l’édition et le style ; inclure l’étape si des conditions ou pondérations distinctes sont modélisées. Garder les quatre styles en exhaustif.
5. Réutiliser la mécanique de couverture du portefeuille sur ces contextes, avec des poids LoH explicitement documentés. Ne pas ajouter de bonus arbitraire à Front ni prétendre calculer des probabilités d’arrivée.
6. Réserver Dirt Medium/Long aux éditions explicites : aucun rétablissement de ces distances dans le socle permanent ou générique.

Les événements peuvent avoir la même combinaison surface/distance/style sans être des doublons : les conditions et les poids peuvent différer. Seuls les contextes réellement équivalents doivent être fusionnés.

Tests à prévoir lors de l’implémentation : absence des tables ou tables vides, calendrier Global inconnu, expiration entre étapes, CM/LoH de même piste mais distincts, météo variable, Dirt Medium/Long uniquement événementiels, cohérence entre profil affiché et calculé, rechargement après changement d’option LoH.

## Attention à la région

Une annonce officielle japonaise mentionne un LoH Dirt Medium pour février 2027, sans piste précise dans cette annonce. Elle confirme la pertinence de garder cette combinaison disponible pour les événements, mais ne fournit ni calendrier ni preset Global.

Source : [annonce officielle japonaise septembre–février](https://umamusume.jp/steam-news/detail?id=3415).
