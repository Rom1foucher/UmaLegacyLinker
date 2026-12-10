# Spec — Priorités White & ajustements rapides en recherche (ULL 1.10)

> **Cadrage 1.10** : cette spec accompagne la sortie centrée sur **Transfer Helper** et le **rework UI**. Elle remplace l'approche `white-priority-editor` (`user_rules` globales) par un duo simple : un **fichier défaut mainteneur** fiable partout + des **ajustements rapides à la volée** strictement limités à la recherche.

---

## 1. Objectifs & principes

1. **Un seul fichier défaut de référence** (données mainteneur) pour **Transfer Helper**, les **comparaisons** et la **recherche par défaut**.
2. **Arrêter le piège des copies complètes** dans *Pondérations* afin que les utilisateurs bénéficient des régénérations futures (Explorer, ajustements experts, `skill_access`).
3. **Offrir un réglage rapide dans la recherche** (à la manière de `+ Filtrer`) pour affiner un build sur 5 niveaux : `✕ Ignorer`, `↓ Réduire`, `↑ Favoriser`, `↑↑ Prioritaire` et `★ Build-defining`.
4. **Protéger Transfer Helper** : aucun ajustement de recherche ne doit jamais biaiser les décisions de transfert.

---

## 2. Architecture du flux

* **Transfer Helper** lit uniquement les priorités livrées (jamais les ajustements de recherche).
* **Recherche (locale et uma.moe)** applique les ajustements rapides **après** les presets de CM et **après** la décote du kit de l'Ace.

---

## 3. Volet 1 — Nettoyage dans *Pondérations*

* Retrait du bouton **« Créer une copie modifiable »**.
* **Aucun fichier configuré (cas standard)** : l'UI affiche que les **priorités livrées** sont actives ; le sélecteur JSON personnalisé reste rangé derrière le repli avancé fermé par défaut.
* **Un fichier personnalisé est déjà configuré (utilisateur venant de ≤ 1.9)** :
  * Le fichier reste chargé pour ne pas casser silencieusement un réglage existant.
  * Une bannière d'avertissement s'affiche **hors repli**, en signalant explicitement les copies complètes qui masquent les priorités 1.10 et futures régénérations.
  * Un bouton en 1 clic **« Revenir aux priorités livrées »** vide le chemin configuré (sans supprimer le fichier du disque) et recharge les priorités livrées.

---

## 4. Volet 2 — Ajustements de White skills dans la recherche

### 4.1 Expérience utilisateur (UI)

* Barre compacte `SearchSkillAdjustmentsBar` placée directement au-dessus des onglets de résultats de la page **Recherche** (locale et uma.moe), toujours visible même quand le panneau latéral est replié.
* Au repos : un seul bouton **`+ White skills`** ouvre `SearchSkillAdjustmentsDialog` (recherche en direct, filtre *Ajustés uniquement*, sélecteur segmenté à 6 états avec explication claire du mode sélectionné).
* Chips actifs triés par niveau (`★` → `↑↑` → `↑` → `↓` → `✕`), en deux parties : cliquer sur le nom ouvre un menu pour changer de niveau en 1 clic, cliquer sur `×` retire immédiatement l'ajustement.
* Boutons **« Tout effacer »** et **« Reclasser »** quand le résultat affiché devient obsolète (en réutilisant le JSON uma.moe local/caché sans appel API lorsqu'il est disponible).
* Persistance long terme dans `LineageContextState` (`search_skill_adjustments`, avec migration automatique depuis `search_boosted_skills` / `search_reduced_skills`).

### 4.2 Comportement de scoring

Appliqué sur le poids effectif $w$ après résolution CM/générique et après kit de l'Ace :

| Mode | Poids effectif | Effet sur `build-defining` |
|---|---|---|
| `✕ Ignorer` | `0.0` | Désactivé pour cette recherche |
| `↓ Réduire` | `min(w * 0.15, 0.15)` | Désactivé pour cette recherche |
| `↑ Favoriser` | `min(max(w * 1.35, 0.95), 1.45)` | Inchangé |
| `↑↑ Prioritaire` | `min(max(w * 1.70, 1.25), 1.75)` | Inchangé |
| `★ Build-defining` | `max(w, 1.10)` | Activé linéairement (sans rendement décroissant ni saturation White) pour cette recherche |
