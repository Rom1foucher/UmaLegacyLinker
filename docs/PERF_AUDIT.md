# Audit de performance de l'UI (1.10)

## Activer la mesure

L'instrumentation est désactivée par défaut. Elle s'active par variable d'environnement, en sources comme avec l'exe :

```powershell
$env:ULL_PROFILE = "1"
# facultatif : $env:ULL_PROFILE_FREEZE_MS = "100"   (seuil de gel, 150 par défaut)
# facultatif : $env:ULL_PROFILE_LOG = "C:\chemin\profil.log"
# facultatif : $env:ULL_PROFILE_STACKS = "1"   (piles Python des gels, sessions courtes seulement)
.venv\Scripts\python.exe qt_app.py          # sources
# ou : .\dist\UmaLegacyLinker\UmaLegacyLinker.exe
```

Le log s'écrit par défaut dans `%APPDATA%\UmaLegacyLinker\ull_profile.log`. Chaque lancement s'y ajoute comme une nouvelle session.

Pour le résumé, classé du plus lent au plus rapide :

```powershell
.venv\Scripts\python.exe scripts\summarize_profile.py
```

Imports détaillés, sans instrumentation : `python -X importtime qt_app.py 2> importtime.txt`.

## Ce qui est mesuré

| Catégorie | Contenu |
|---|---|
| `startup` | Durée de chaque phase de démarrage, plus le temps total depuis la création du process, bootloader PyInstaller compris |
| `page` | Construction d'une page à sa première ouverture, puis délai jusqu'au retour au repos de la boucle d'événements à chaque affichage |
| `ui` | Callbacks de résultat de tâche, chargement d'une révision, menu d'historique, thème et accent, retraduction |
| `freeze` | Toute pause du thread UI au-delà du seuil, avec l'action mesurée en cours, et les piles Python si `ULL_PROFILE_STACKS=1` |

## Scénario (à jouer en sources, puis avec l'exe)

Avant de commencer, relève les tailles de ton vrai dossier de sortie :

```powershell
Get-ChildItem <dossier output> -Filter *.json | Sort-Object Length -Descending | Select-Object Name, @{n='Mo';e={[math]::Round($_.Length/1MB,1)}}
```

1. **Démarrage à froid.** Redémarre Windows, ou au minimum attends quelques minutes sans lancer l'app. Lance-la, attends l'accueil, puis ferme.
2. **Démarrage à chaud.** Relance aussitôt, trois fois de suite.
3. **Première ouverture de chaque page**, dans l'ordre : Données, Recherche, Transfer Helper, Pondérations, Paramètres, puis retour à l'Accueil.
4. **Recherche, pour chaque famille** (paires, parents, grands-parents, parents uma.moe, GP uma.moe) : ouvrir l'onglet, puis Historique → Exécution courante, Historique → Exécution précédente, et Comparer courant ↔ précédent. Ferme la comparaison au bout de quelques secondes.
5. **Recherche, un calcul local et un calcul uma.moe** (ou un import) jusqu'à l'affichage des résultats.
6. **Transfer Helper** : analyse complète, puis Historique → courant, précédent et comparaison.
7. **Vue lignée** : ouvrir, zoomer, faire défiler, fermer.
8. **Apparence** : thème clair, sombre, système ; deux accents ; taille du texte au minimum puis au maximum.
9. **DPI** : rejoue les étapes 2, 3 et 8 avec Windows à 125 %, puis à 150 %.

Envoie-moi le fichier `ull_profile.log` complet et la liste des tailles de fichiers.

## Seuils retenus

- Démarrage à chaud : moins de 2 s jusqu'au premier repos de la boucle d'événements.
- Ouverture d'une page : moins de 300 ms.
- Aucun gel de plus de 150 ms, hors chargement explicite. Un chargement explicite doit afficher un indicateur de progression.

## Limites connues

Relever la pile du thread UI depuis un autre thread n'est pas fiable sous PySide : pendant l'audit, une longue session sur trois a planté. Les piles sont donc désactivées par défaut. Ne les active que pour une session courte et ciblée.

Le watchdog ne peut pas relever de pile tant que du code C garde le GIL, par exemple pendant `json.loads` sur une grosse chaîne. Il relève alors la pile dès que le GIL est rendu : elle montre l'appelant juste après l'appel bloquant. La durée du gel reste exacte, car elle est mesurée par le battement de la boucle d'événements elle-même.
