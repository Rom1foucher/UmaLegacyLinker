# Changelog

This project uses feature-level semantic versioning. Small internal iterations are consolidated into the nearest meaningful release instead of receiving their own public version.

## 1.10.0 - White priorities from the Skill Explorer, loop protection and result filters

### Added

- Add an inline collapsible uma.moe-inspired `Filters` panel directly above
  every result table (pairs, branches, future GPs, uma.moe parents and GPs):
  live 2×2 grid for Blue Sparks, Pink Sparks (with quick `3★/6★/9★` presets),
  White/Race/Unique Sparks (category filter + search) and Costumes (include or
  exclude, position, local/remote origin). Active criteria show as
  colour-coded split chips (click label to open and adjust, click `×` to
  remove) alongside a "shown of total" counter, reading the Sparks and
  costumes already stored in each ranked row without recomputing scores and
  persisting per result family.
- Add a persisted `+ White skills` bar and modal editor above the Search result
  tabs for quick per-search fine-tuning across five modes (`Ignore`, `Reduce`,
  `Boost`, `Priority`, `Build-defining`). Adjustments apply after CM presets
  and Ace-kit modulation across local searches, uma.moe auto-UQL queries and
  remote reranking (reusing cached remote pools on disk), while remaining
  strictly isolated from Transfer Helper.
- Let White skills be flagged as build defining per running style (e.g.
  Groundwork for Front) from a new Weights section. A flagged skill is valued
  by its expected procs instead of the concave probability curve and stays out
  of the White saturation, in every White model (local search, uma.moe,
  Transfer Helper, comparisons). Nothing is flagged by default.
- Add opt-in UI profiling: `ULL_PROFILE=1` logs startup phases, first page
  openings, UI-thread callbacks and freezes over 150 ms with sampled Python
  stacks (`ULL_PROFILE_STACKS`); `scripts/summarize_profile.py` ranks the log.
- Add a frozen-reference workflow for Transfer Helper
  (`scripts/transfer_baseline.py`) with a report diff that fails on unexplained
  protection losses.

### Changed

- Rebalance `resources/default_parent_scoring.json` for Grand Masters: lower
  the overall Blue share in favour of Distance S and White skills in
  `parent_pair` / `transfer_helper.branch_weights` (`distance_s` 0.31,
  `white_skill` 0.39, `blue` 0.14) and align `parent_branch` (`distance_s`
  0.28, `white_skill` 0.42, `blue` 0.13, `unique` 0.05); adjust `blue_star_quality`
  2★ from 0.78 to 0.60, tune per-distance Blue stat weights and distance
  influences for Sprint/Mile/Medium/Long, and clear the legacy
  `straight_descent` entry from `transfer_helper.spark_protection.build_defining_skill_keys`.
- Clean up the Weights page custom White priorities workflow: remove the
  full-copy generator button, keep the custom JSON override selector inside
  the collapsed expert section, and surface a visible warning banner with a
  one-click reset to bundled priorities when a full copy, deprecated custom
  file or missing path is active.
- Regenerate the default White priorities and the CM presets' exact-course
  skill rules from a uma.moe Skill Explorer snapshot (2026-11-27) with
  `scripts/generate_white_priorities.py`: per Surface × Distance × Style
  values, exact-course values for each CM, forced values for skills that need
  a prepared build, a few documented expert corrections, and a per-style
  access estimate: how often the typical Grand Masters decks of each style
  already hint or give a skill (card hints and events, outings, golds), built
  with `scripts/build_skill_access.py`.
- Lower, in lineage search, the White value of Sparks whose white skill is in
  the selected Ace's own skill kit (initial or awakening skills); configurable
  under `ace_kit` in the scoring weights.
- With a CM preset selected, an exact-course skill rule of that preset now
  replaces the fixed course-condition value of a matched green skill (rotation,
  racecourse, ground, weather, season); the fixed values only apply to greens
  the preset does not set.
- Keep Transfer Helper duel headers and Spark comparisons on the same role,
  course profile and Ace; avoid inferring a profile for an unscoped comparison.
- Use six permanent surface/distance archetypes without repeated generic or
  Team Trials contexts. Reserve Dirt Medium/Long for explicit event profiles.
- Combine upcoming CMs and LoHs under one chronological event limit. Refresh
  sourced Global dates, preserve confirmed/estimated provenance, add fifteen
  LoH presets with variable weather/ground, and retain Global MDB priority.
- Expose Transfer Helper scope settings beside Analyse, keep report actions in
  their own menu, and distinguish style-loop packages from individual Sparks.
  Mark loaded reports stale when their saved scope no longer matches.
- Preserve full comparison-card scores at large text scales on narrow windows;
  stabilize the Qt test application lifetime and remove unused translations.
- Apply the v0.5 light/aluminium and dark/graphite design tokens across the Qt
  shell, tables, lineage/calendar canvases, diagnostics and charts. Bundle
  Archivo and Martian Mono fonts under their OFL notices; load genuine static
  weights for reliable Qt text rendering, with Martian Mono at native width 87.5.
- Add persisted system/light/dark appearance and six fixed user accents:
  chromate (default), violet, cyan, magenta, red and blue. Keep them independent
  of status and factor tokens; switching theme never changes the chosen accent.
- Choose ink/white accent text by contrast (at least 4.5:1) and tint selected
  rows by mixing 18% accent with the theme's raised surface.
- Keep result-tab status icons readable on every selected accent; refresh
  icon colours on tab/theme changes and render native 1x/2x/3x variants.
- Use DirectWrite by default on Windows and grayscale text antialiasing with
  vertical hinting. Resolve `run.bat` through the build's PATH Python; add
  `--diagnose-fonts` for runtime, font asset and DPI checks.
- Rework Transfer Helper as a score-ordered mass-transfer list with inline
  reasons, a role-first explanation panel, score-band coverage and aligned Spark
  duels. Open on strictly safe and recommended candidates, keep every verdict
  available through filters, retain lineage as an optional view and flag older
  reports that lack role-level evidence.
- Add a game-roster grid view, preserving score order and marking each veteran
  to keep, review or transfer; let users set the column count, defaulting to five.
- Keep a single-branch lineage visible when no scored role is available, and
  consolidate same-stat Blue totals across differing factor-group IDs in duel
  and lineage comparisons.
- Add optional Transfer Helper protection for manually selected White Sparks
  and for White Spark loop projects: the four UmaLadder Front/Pace/Late/End
  presets (editable and restorable) plus user projects, edited from the scope
  dialog. A copy's loop level is read from its own lineage; each protected
  project keeps its best lineages, each character's best lineage and the best
  carriers of every needed skill ("+" Sparks are not carriers). A strict
  transfer now also requires the replacement to cover the copy's loop skill by
  skill, and the reason names the retained copy covering it or the loss.
- Offer the racing utility floor in the Transfer Helper scope with its risk;
  the default becomes strict (0.90). Label event roles race first.
- Show nearest role comparisons for portfolio-covered copies even when none
  qualify for the top band, distinguish missing role evidence from a failed
  score check. Transfer Helper reports move to format 15.

- Compute result provenance in the worker and read each scoring file once on
  the Transfer page instead of re-parsing result files on the UI thread.
- Remove the candidate comparison and the Filters button from Search, the image
  cache line from the lineage view and the legacy GameTora download cleanup.

### Fixed

- Fix UI freezes found by the 1.10 audit on 220–430 MB result files: parsed
  result files are cached (switching families or local revisions drops from
  ~1 s to ~10 ms), theme, accent and text-size changes re-render only the
  visible page (~5 s to ~1.6 s), modal comparison and lineage dialogs are
  destroyed after use, combo avatars decode in slices and the Search auto-load
  starts after the page paints.
- Fix layout defects: long names keep their start visible, summary rows share
  an icon gutter, the Search toolbar and online actions wrap instead of
  clipping, the Weights page scrolls, and primary buttons match their
  neighbours' height.
- Stop the stack-sampling watchdog from crashing long sessions; it is now
  opt-in.
- Keep uma.moe pagination going when a broad cohort only returns parents
  already collected by another cohort, and keep the pages already fetched when
  a later page fails (reported as a partial result).
- Decode game textures without loading UnityPy's audio exporter, so the
  Windows bundle no longer needs FMOD's native library.
- Start normally when a configured or detected game drive is offline or
  locked.
- Link each White Spark to the skill its MDB hint effect grants instead of
  assuming matching group IDs. Racing Spirit Sparks no longer borrow the
  neighbouring skill's conditions, and Ignited Spirit "+" and Eyes on the Goal
  Sparks now receive their configured White priority instead of zero.
- Prevent `"+"` White Spark variants (e.g. `Racing Spirit: Stamina +`) from
  colliding with their base Spark key across Transfer Helper scope selection,
  heritage diagnostics, white-generation scoring (`_white_generation_support_score`
  and `white_generation_carrier_count`), `skill_weights_template.json`
  generation and loop-project autocomplete, while keeping their Ace
  skill-hint probability contribution intact.

## 1.9.0 - Desktop hardening and faster lineage searches

### Added

- License project-owned material under GPL-3.0-only and include the licence text
  in the Windows bundle.
- Side-by-side candidate and current/previous-run comparisons with original
  diagnostics, provenance and numeric deltas.
- Navigation to the retained predecessor of Search and Transfer Helper outputs.
- Independent lineage/calendar zoom, persisted expert views and table state,
  cached trainee portraits and painted domain/status icons.
- Application artwork for source and Windows builds, with a multiresolution
  Windows ICO and a transparent 512 px PNG fallback in `resources/branding/`.

### Changed

- Isolate CPU-heavy desktop operations in a spawned backend, with typed IPC,
  cooperative cancellation and bounded termination. Pair searches can use an
  ordered spawn pool with up to four workers automatically.
- Prepare reusable numeric inputs, cache curves/G1 transitions per search and
  defer detailed diagnostics to retained candidates, preserving canonical
  accumulation order and exact-mode ranking semantics.
- Screen generic GP pairs with the E2 G1 estimate, rescore up to twice the
  requested result count with the exact Standard planner, and build complete
  Standard/Trackblazer details only for finalists. Export exact finalist rows
  in JSON and CSV; retain exhaustive ranking/all-pairs CSV through
  `ULL_G1_RANKING=exact`. Global top recall is not guaranteed by screening.
  Fixed-opposing-parent GP searches remain exact.
- Group Qt-free services/engines under `uma_legacy_linker/` and bundled profiles
  and icons under `resources/`, keeping `cli.py` and `qt_app.py` stable.
- Expand Transfer Helper replacement and portfolio evidence, per-context score
  deltas, source identity and protected-Spark diagnostics.
- Improve linked-data freshness, extractor guidance, shared Search context,
  numeric typography, accessibility, bilingual errors and weight editing.
- Consolidate technical documentation into architecture, scoring, configuration,
  release and third-party contracts. Refresh the README with demonstrations and
  setup instructions. Remove superseded design/performance notes and
  unused request-discovery/UI helpers and the obsolete Transfer classifier.
  Migrate its safety regressions to production portfolio classification.
- Keep Umalator as a CLI diagnostic; remove its unused desktop import control.
- Package the Windows executable and its bundled binaries without UPX
  compression. The download is larger and the shipped binaries keep their
  original bytes.

### Fixed

- Correct the PySide6 6.8 OpenType-tag call that could break lazy page creation.
- Replace font-dependent navigation glyphs with bundled SVG icons.
- Parent the Search conditions reset button before making it visible, preventing
  a temporary top-level window during page construction.
- Translate the exact G1 reranking progress message in English.

## 1.8.0 - Search workspace redesign and uma.moe retrieval overhaul

Published as a GitHub prerelease under tag `v1.8.0`; no stable 1.8.0 was published.

- The desktop launcher (`run.bat`) no longer leaves a blank console window open behind the app for the whole session; it now starts through the windowed Python interpreter when one is available.
- The weight editor's mode_weights rows for the final-pair score keep their own wording instead of silently falling back to the shorter label `course_conditions` overrides use for the same field names.
- Reworked uma.moe retrieval around the measured `/api/v3/search` behaviour: requests now sort by White count descending, send Ace/target-parent affinity context and cap the API soft-white set to the 16 strongest profile skills. Valid empty cohorts no longer masquerade as API failures, main-parent filters use the documented fixed names after complete card-to-character resolution, and transient 429/5xx/network failures retry with bounded exponential backoff and visible diagnostics.
- Result tabs now report whether they still match your settings. Each family digests exactly the inputs it consumes, so a grandparent option no longer marks a local ranking out of date, and a result read from disk stays labelled as loaded rather than being guessed fresh or stale. The active family also states it in words beside the result.
- The detail browser can be hidden outright instead of squeezed below the width its diagnostics were built for, handing the full width back to the table on narrow workspaces.
- Replaced the single result slot with one tab per result family (pairs, parents, future GPs, remote parents, remote GPs). Each keeps its own last result, so running one search no longer destroys another, and the two remote searches no longer share a pane. One adaptive toolbar and `Ctrl+Enter` replace the five run buttons and two menus; loading the latest result is scoped to the visible tab, and a result read from disk is labelled as loaded rather than passed off as fresh. Each tab states what it answers before its first run, and the active online tab drives the matching options section in the rail.
- Rail sections lay out in a single column so their settings fit the rail instead of scrolling sideways behind a hidden bar, and the rail now yields to narrow windows while remembering the preference for when there is room again.
- Moved the uma.moe search options out of their two modal editors into the context rail, and split their storage to match: retrieval preferences, remote-lineage minima and costume allow/exclude lists are shared by both remote searches, while pairing, the fixed local veteran, pool sizes, the fetch limit and the offline import path now belong to each search. Editing the parent filters no longer rewrites the grandparent search, and the fixed local veteran is no longer one stored value meaning two different roles. Existing configurations keep their previous behaviour until one side is edited. A required costume that conflicts with the allow/exclude lists is reported inline and stays visible on the collapsed section.
- Split the Search workspace into a collapsible context rail and a full-height result area instead of stacking configuration above the results. Every section header keeps stating its effective values, its modified state and its reset action, so a collapsed rail still shows what the next calculation will use. The static race conditions moved out of their modal editor into the rail, and the rail can be hidden entirely on narrow windows.

## 1.7.2 - Search, planning and Transfer Helper portfolio

- Fixed Lineage Planner export compatibility with the current uma.moe v1 import envelope, then exposed file and clipboard export directly on uma.moe parent-pair results while preserving race-saddle histories.
- Fixed the uma.moe request pipeline so structured filters, planned cohorts and per-factor Blue/Pink lineage minima reach `/api/v3/search` before the result cap and are revalidated locally. Automatic searches retain every valid candidate up to the exact-scoring ceiling.
- Added shared and one-sided G1 diagnostics plus a three-year optimal planning calendar. It locks character objectives, exposes an objective-free Trackblazer schedule, labels local/remote unilateral races, keeps streak risks visible and uses cached GameTora banners without unsafe enlargement.
- Moved Scenario Sparks into the Blue component and score them from their MDB stat target, 3/6/9% event rate, carrier affinity and both Inspiration Events. Race Sparks retain their separate stat and granted-skill utility.
- Replaced the separate local and uma.moe screens with one Search workspace and shared live Ace, parent, race, conditions and scoring context. Added explicit local final-pair, parent-branch and future-grandparent actions, centralized remote filters/imports and restored complete local lineage previews.
- Replaced the linear one-sided-G1 projection with a configurable Independent Training win cutoff based on the target costume's aptitudes, initial Pinks from both complete GP branches, the MDB race constraints and consecutive-race penalties. Planning diagnostics expose base/effective chances and races rejected by the cutoff.
- Rebuilt Transfer Helper around a stable same-costume collection portfolio. Fast mode now evaluates seven permanent Turf/Dirt archetypes over Front/Pace/Backline with naturally B+ Aces, while upcoming CM and Team Trials scopes are optional and exhaustive audit restores all styles/Aces. Locked and memo-tagged veterans are preserved from the linked export; high-value 2★ direct Whites, 3★ non-style Pinks, repeated/rare Sparks and packages are covered collectively. Verdicts now distinguish Protected, Keep, Strictly safe transfer, Recommended transfer and Review, and no longer invent a universal replacement for collectively redundant copies. Strictly-safe one-to-one verdicts are reserved for exhaustive audits; fast-mode redundancies remain recommendations.
- Added visible Transfer Helper controls for Fast or Exhaustive (slow) analysis, upcoming Champion Meetings and their limit, Team Trials and generic surface/distance/style profiles. The selected scope is applied to the effective scoring profile for that run and remembered by the interface.
- Made Crazyfellow's inheritance formula the documented and regression-tested reference for Pink, White/Race and Scenario-Spark proc probabilities: base rate multiplied only by the carrier's individual compatibility. The lower observed GP rate emerges from the smaller GP compatibility formula, not an additional fixed position multiplier. Scenario diagnostics now retain MDB factor identities, keeping normal and `+` variants distinct even when their display names slugify identically. Updated the projected-future-parent G1 regression to include the opposing parent's unilateral race, which creates the eventual parent↔parent link.
- Moved the complete automated suite and i18n audit into `tests/`. The Windows release build now runs every non-runtime test with pytest, discovers every Qt runtime test and executes each in an isolated process, then checks bilingual coverage before packaging. Release/version consistency and local documentation links are covered by regression tests.
- Updated the README and scoring, UI, third-party and release documentation for the portfolio model, current Search workspace, Crazyfellow attribution, self-contained Windows bundle and v1.7.2 workflow. Cleaned stale Transfer Helper wording in exported safety notes and logs.

## 1.7.1 - Preset and export fixes

- Fixed course-preset persistence in the Qt interface, including the explicit no-preset state, complete condition replacement when switching presets and preserving a preset when only the running style changes.
- Unified the Ace, target parent, race profile, course preset, exact conditions and scoring inputs into one live context shared by the Lineage Optimisation and uma.moe pages. Both pages now display and edit every shared race/scoring input they consume.
- Extended that live scoring context to the Weights page, so custom-scoring activation and the individual White Skill priority file stay synchronized in every direction. Added a precise guide for complete and partial priority JSON files and stricter validation for exact-profile rules.
- Applied an explicit dark palette to standard selectors, searchable dropdowns and detached completer popups so native Windows popup styling cannot produce white text on a white background.

## 1.7.0 - PySide6 becomes the only interface

- Added umadump as a second extraction backend, selected automatically from the tool's name. It is run once from the output folder so its exports land beside the other artefacts, and its `trained_chara_data.json` feeds the linker unchanged.
- Skipped borrowed veterans everywhere: the game reports the ones rented for an in-progress career with a non-zero `use_type`, and nothing filtered them, so they were ranked, counted and offered for transfer as if they were owned.
- Promoted the PySide6 interface to the sole desktop UI and removed the legacy Tkinter application (`app.py`, `autocomplete.py`, their tests, the old spec and launcher). The sidebar's "stable interface" switch and the Qt preview badge are gone.
- Exposed the 1.6.0 contextual grandparent search in the Qt uma.moe page: an opposing-parent context (none, a local veteran, or candidates extracted from an exported pair result or API response), an offline "Local GP pairs" ranking that skips the API entirely, per-factor lineage star filters mirroring the uma.moe sliders, and a dedicated Surface-cohort toggle. Aligned the page with 1.6.0's structured filters by dropping the stale Dirt-only option and the free-text/auto UQL controls; the generated UQL stays visible read-only.
- Added cooperative cancellation of long-running tasks from the status bar, reusing the logger/progress callbacks as checkpoints without any engine change.
- Extracted the headless command line into a standalone `cli.py` that imports the engines directly, so linking, catalogue generation, ranking and the Transfer Helper no longer depend on any UI toolkit.
- Reorganised the Qt weight editor into explicit scoring domains and 51 gameplay subcategories, with bilingual contextual help, purpose-built controls and collapsible calculation blocks.
- Made normalised group weights independently editable, with non-mutating distribution previews, live donut charts and separate value/block reset actions.
- Covered the contextual GP search in the Qt weight catalogue, including API retrieval cohorts, local × remote preselection, fixed-opposing-parent settings and target-surface aptitude policy.
- Added a top-down lineage inspector for local and uma.moe results, with costume artwork, White Skill icons, rich Spark summaries, inheritance probabilities, aptitude badges and result diagnostics.
- Added an optional bounded image cache with offline reuse, placeholders and direct cache controls.
- Kept the historical Umalator importer in a dedicated "Tools and diagnostics" page, separate from the primary scoring workflow.
- Switched the Windows build and release workflow to the Qt bundle only (`UmaLegacyLinkerQt-win64.zip`), removed the redundant preview workflow, and updated the docs, run script and release checklist accordingly.
- Added a bilingual visual layout audit covering every page, result pane and lineage variant at three viewport sizes; the Windows workflow uploads its screenshots and report.
- Fixed the standalone CLI configuration imports so parent ranking and Transfer Helper commands complete successfully, and covered both dispatch paths with regression tests.
- Closed extractor subprocess streams deterministically and aligned the 1.7.0 Windows metadata, PyInstaller manifest, release workflow and Qt-only documentation.
- Extended optional uma.moe API-key persistence to Linux and macOS with a versioned local-file fallback, atomic writes, strict `0700`/`0600` permissions and an explicit unencrypted-storage warning; Windows keeps DPAPI and remains compatible with legacy saved payloads.
- Added an independent Transfer Helper Spark-protection floor: direct White and skill-granting Race Sparks are normalised by effective skill, evaluated at their maximum utility over the active CM/Team Trials scope, enriched with current-MDB support-hint availability, and compared against the proposed replacement by carriers, stars, neutral inheritance probability, direct future-GP placement and configurable packages. Non-preserved assets now raise `safe_transfer` to `review` or `likely_keep` without altering the primary score, with bilingual UI and JSON/CSV diagnostics.

## 1.6.0 - Contextual grandparent search and full English coverage

- Added an optional opposing-parent branch to future-grandparent searches (local, imported or from uma.moe). With one set, GP1/GP2 are ranked through the canonical six-member final-pair engine instead of the generic heuristic, with a projected G1 plan spanning both candidate GPs and the opposing parent, and matching contextual diagnostics/CSV fields.
- Added a "Paires de GP locales" action on the Lineage Optimisation tab: ranks every local times local grandparent pair with the exact uma.moe GP engine (same settings, including the contextual opposing-parent mode above), fully offline. Symmetric duplicates are evaluated once.
- Split target-surface aptitude from running-style pinks throughout parent branches and final pairs, with a configurable policy (B as the minimum gate, A as a soft preference, Distance S as the primary constraint) and below-minimum readiness/probability scoring, and surfaced surface status, stars and probabilities across diagnostics and CSV exports.
- Reworked automatic uma.moe parent and grandparent retrieval into distance, target-surface and broad/White cohorts, with the surface cohort now independently optional per search and skipped automatically once a locked local branch already covers the target. Contextual API cohorts consume only the remaining aptitude deficit, and known White coverage is softly de-prioritized for retrieval.
- Added per-factor lineage filters on both uma.moe searches, mirroring the site's sliders: Blue and Pink star-sum minimums over the remote Main plus its two parents, applied locally after download since the API only confirms a Main-only pink parameter.
- Replaced the free-text UQL/Auto controls with the filters actually supported by `/api/v3/search`, and every search-filter group now carries a hint on what it does, what it applies to, and when to use it.
- Reworked the search popup: shows every match with a scrollable list and result counter instead of a hard 12-item cutoff, full keyboard navigation, and a native dropdown kept in sync with the filter. Fixed it not staying closed after picking an option or clicking away, and scrolling on its own, both caused by focus alone reopening the list.
- Fixed two related crashes in contextual grandparent search: the app's own retrieval-plan diagnostics could be mistaken for the real candidate list and silently drop every genuine candidate, and the detailed-row builder could read stale component keys once ranking swapped to the exact pair engine.
- Audited the full FR/EN coverage of the interface, logs and result panels with a dedicated checker (kept in the repo as `check_i18n.py`); status labels, breakdown labels and decimal separators now render correctly in either language, including in composite and log messages built by string concatenation.
- Simplified the interface: removed the legacy tools tab (its one diagnostic import moved under Pondérations) and the umadump discovery button, condensed the affinity columns and the Transfer Helper intro/verdict legend (added the missing "Probablement conserver" verdict with a direct link to its thresholds), and grouped the uma.moe G1 plan and API fetch limit under a collapsible "Options avancées" section.
- Selecting an Ace matching the parent to produce now clears the field with an explicit notice instead of silently substituting another character.
- Added cooperative task cancellation from the status bar, and linking completion now points to the next step in the status bar and log.
- Migrated pre-V17 `pink_other` overrides without changing their total pink allocation.

## 1.5.0 — uma.moe Lineage Planner export

- Unified future-grandparent weights across local ranking, Transfer Helper and uma.moe pair searches.
- Removed the obsolete independent uma.moe GP-pair weight tables and migrated legacy overrides.
- Added effective-weight diagnostics, unique-Spark scoring and separate affinity/G1 components to online GP pairs.
- Kept production-run affinity as a balanced non-weighted diagnostic instead of a hidden saturated component.
- Added a standalone, one-file Windows executable build with embedded default profiles and version metadata.
- Added tag-driven GitHub releases containing the Windows executable and its SHA-256 checksum.
- Added optional uma.moe API-key persistence protected by Windows DPAPI for the current user account.
- Added native Lineage Planner v1 JSON export for selected final parent pairs.
- Added export actions to both local optimiser results and local × uma.moe parent results.
- Preserved complete local veteran, Spark, race and succession data from `data.json`, including great-grandparents when present.
- Added compact Spark-based fallback export for remote lineage members returned by uma.moe.
- Completed English translations for optimiser detail panels and related runtime diagnostics.
- Prevented a target parent Uma from being selected as its own grandparent, including alternate costumes; the target Ace remains eligible.

## 1.4.0 — Interface polish, diagnostics and terminology

- Completed the English coverage of dynamic UI text, runtime logs and scoring details, with consistent terminology for costume variants, trained veterans and Sparks.
- Made result-table columns sortable in ascending or descending order.
- Made uma.moe Friend IDs copyable by clicking their table cell, with an explicit clipboard confirmation.
- Added Transfer Helper filtering by verdict followed by in-game score ordering.
- Added current and replacement Spark details to Transfer Helper reports, logs and the result inspector.
- Added an explicit summary of the Ace, target parent, active profile, course conditions and pairing mode used by uma.moe.
- Fixed optional uma.moe costume filters so an omitted exclusion list no longer aborts a search.
- Documented a safe process-based parallelisation path for expensive pair searches and Transfer Helper scans.
- Clarified repository hygiene: tests are source code and are intentionally versioned.
- Reworked the README into a shorter operational overview and documented the planned migration from UmaExtractor to umadump.

## 1.3.0 — Ace inheritance model and online constraints

- Split scoring into dedicated future-grandparent, parent-branch and final-parent-pair modes.
- Added modern G1-only individual affinity calculations and conservative aptitude inheritance probabilities.
- Strongly prioritised starting at Distance A, with configurable Distance B compensation and diminishing returns for Distance S probability.
- Reworked white-skill scoring around real inheritance probabilities, lineage carriers and distinct-skill diversity.
- Rebalanced blue-stat value by target distance profile.
- Added required, allowed and excluded parent costume constraints to uma.moe parent searches.
- Integrated skills granted by Race Sparks using their real inheritance rates and merged duplicate race/white sources.
- Improved production-run affinity, future-grandparent saturation and detailed inheritance diagnostics.

## 1.2.0 — Configurable scoring and optimiser UX

- Added editable scoring profiles with automatic migration of older configurations.
- Added autocomplete and alphabetical sorting to Ace, parent, grandparent and preset selectors.
- Improved searchable pickers, filtering behaviour and editor section persistence.
- Added percentage and decimal weight input and clearer override status reporting.
- Fixed course-preset mapping for Ooi/Ohi.
- Recalibrated manual white-skill priorities around parent-farming rarity and practical inheritance value.

## 1.1.0 — Transfer Helper and English interface

- Added an English interface and language-aware activity log.
- Added Transfer Helper to evaluate each local veteran as both a parent and future grandparent.
- Limited cleanup analysis by default to the next five Champion Meetings and five Team Trials profiles.
- Added conservative same-costume dominance checks and four verdict levels: Keep, Likely Keep, Review and Safe Transfer.
- Added distribution-aware usefulness scoring, configurable thresholds and detailed JSON/CSV reports.
- Included in-game rank, evaluation score, stats, grandparents, context evidence and proposed replacements.

## 1.0.0 — Initial release

- Linked local veteran exports against the current `master.mdb`.
- Added parent-lineage analysis, affinity and Spark scoring.
- Added uma.moe integration for remote grandparent and parent searches.
- Added GUI and CLI workflows.
- Added project documentation and reproducible JSON/CSV outputs.
