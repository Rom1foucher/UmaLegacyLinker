# Prototype charte v0.5 — rendu v7

Patch incrémental à appliquer après le v6 avec `git apply`, puis relancer `run.bat`.
Les calculs et l’organisation de l’interface sont conservés.

- Badges de rang : tableaux à 24 px, relevés à 32 px. Sous 28 px, la variante sombre
  retire le liseré et utilise une plaque teintée. La variante claire conserve les
  SVG petits fournis. Les versions grandes restent les SVG fournis.
- Le HTML reçoit des PNG à densité 3×, avec une taille logique explicite : le DPR
  ne choisit jamais la variante. Les icônes natives reçoivent des rasters 1×,
  1,25×, 1,5×, 1,75×, 2× et 3×.
- La sélection porte un filet d’accent de 3 px sur toute la hauteur de la première
  cellule de rang, à la place du carré. La couleur reste l’accent fixe choisi.
- Les spinboxes entières et décimales, les tris et les combobox ont des chevrons
  SVG explicites. Les chevrons de 16 px ont un trait de 2 px et une zone de clic
  de 26 px pour les spinboxes. Les interactions et limites restent natives Qt.
- Les petits en-têtes et les valeurs principales utilisent une graisse 600 réelle.
- Sous Windows, le lancement choisit FreeType pour tester le rendu en niveaux de
  gris à la place des franges colorées visibles dans la capture utilisateur.
  Un moteur explicitement configuré via `QT_QPA_PLATFORM` est respecté.
  Qt documente ce moteur dans <https://doc.qt.io/qt-6.8/qt-conf.html>.

Le rendu Windows n’est pas exécuté dans cet environnement Linux. Sa validation
visuelle reste à faire sur la machine utilisateur. Les contrôles Qt, les seuils de
badges, la sélection et le rendu des deux polices sont testés hors écran ici.

Si le texte reste étrange :

```powershell
python .\qt_app.py --diagnose-fonts > .\font-diagnostics-v7.json
```

Le rapport indique le moteur demandé, le DPR et les fontes réellement chargées.
`raster_samples` mesure la couverture intermédiaire des glyphes (lissage) et les
pixels à franges RGB sur un fond opaque noir/blanc. Un nombre nul de pixels de
couverture intermédiaire révèle un problème réel de rasterisation pour cet essai.
