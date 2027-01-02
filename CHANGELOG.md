# Changelog

All notable changes to `autocad-master` (`dsh-autocad-master`) are documented in this file.

## [4.1.0] - 2027-01-02

### Added
- **Non-invasive DXF Deep Audit (`scripts/dxf_deep_audit.py` wired into `scripts/cad_bridge.py`)**:
  - Recursive `INSERT` block expansion so composite multi-panel drawings are fully audited.
  - `broken_dimension_blocks` blocking gate executed **before** `doc.audit()` to catch missing/empty `*D*` anonymous geometry blocks that hide native dimensions in AutoCAD.
  - `*D*` native dimension measurement text collision auditing (`dimension_text_collisions`).
  - Calibrated TTF Chinese font width factors (`1.40×h` CJK/full-width/circled numerals, `0.78×h` uppercase, `0.66×h` lowercase/digits; SHX preserved) with hard `text_line_collisions`, near-miss `text_line_near_hits`, `text_out_of_frame` inner-border overflow detection, and `non_windows_fonts` alerts.
  - `text_hatch_collisions` (guarded by area bounds) and cross-layer `steel_concrete_penetrations` detection.
  - Scale-aware `member_clearance` (`--scale <denom>`) with explicit `blind_spot_notices` when member layers cannot be identified.
  - Expanded `engineering_lint` (file name leaks, generic `snake_case` code tokens, inline code equations, draft/rework process words, prefix-grouped plate-thickness consistency, and `duplicate_legend_symbol`).
  - `recommended_helpers` footer hints to prevent post-compaction helper bypass.
- **2D Sheet Capacity Pre-Check & Panel Merge (`scripts/cad_layout_helper.py` + `cad_bridge.py sheet-budget`)**:
  - Added `check_sheet_capacity()` with deterministic 2D shelf packing (`can_pack_2d` / `CANNOT_PACK_2D`), dual-scale views (`scale_x` / `scale_y`), `pad_w` / `pad_h`, `min_border_margin_mm`, and multi-row bar detail spacing validation.
  - Added `ensure_dimension_geometry(doc)` and `merge_dxf_panels()` to rebuild `*D*` geometry blocks during multi-sheet merging.
- **Deliverable Verification & Strict Blind-Review Gates (`scripts/checklist_guard.py` + `cad_bridge.py`)**:
  - Added `verify-checklist <deliverable_checklist.json>` and `verify-review <manifest> --checklist <checklist.json>` (normalizes `status`, separates binary vs text non-empty evidence validation, blocks `PLANNED`/`MISSING`, placeholder details, and undocumented scale deviations/waivers).
  - Enhanced `crop` with `image_sha256`, `generated_at`, `crop_box`, `--source-image` / `--source-pdf` coordinate-mapped pixel cropping from real AutoCAD exports, `--source-script`, `--auto-expand`, and calibrated `cropped_text_warning` detection.
  - Added `verify-review --strict-blind` enforcing `text_quotes` (≥2), `geometry_facts` (≥20 chars), `SELF_REVIEW_WARNING`, `SUSPECT_BATCH_STAMPING` (burst timestamp / high Jaccard similarity when `total >= 4`), and `source_script` freshness checks.
  - Added Windows `CreateFileW(share=0)` lock pre-check in `convert`, returning structured `TARGET_LOCKED` without deleting/overwriting locked `.dwg` files.
- **Structural Helper Hard Assertions & Code-Year Metadata**:
  - `scripts/gb50017_helper.py`: added `design_strength_gb50017()` (GB 50017-2017 Table 4.4.1 with Q235 `(215, 205, 200, 200, 200)` MPa and `[A-E]` grade suffix support), `check_axial_force()` (tension strength + `tension_lambda_limit` `[λ]` gate, compression reusing verified `φ`), and unified `"standard_ref": "GB 50017-2017"`.
  - `scripts/steel_truss_helper.py`: added 10 constructive hard assertions (`assert_node_topology`, `assert_unequal_angle_section_orientation`, `assert_support_elevation_clearance`, `assert_weld_arrow_on_seam`, `assert_stiffener_cope_orientation`, `assert_splice_weld_gap_deduction`, `assert_member_embedment_length`, `assert_support_gusset_stiffener_height_sync`, `assert_anchor_washer_clearance`, `assert_purlinless_ridge_and_weld_symbols`) and `"standard_ref": "GB 50017-2017"`.
  - `scripts/gb50010_helper.py`: added single-source bent-bar generator `compute_bent_bar_segments()` and per-segment sync gate `assert_elevation_detail_bar_sync()` (blocks total-length-preserving segment drift) plus `"standard_ref": "GB 50010-2010(2015)"`.
- **Word DOCX & PDF Dual-Audit (`scripts/doc_table_qa.py`)**:
  - Added `audit-docx` (with optional `--stale-token` and `--pdf` joint audit): precision `NON_NATIVE_FORMULA` detection (whitelists reference superscripts `[1]` and unit/scientific powers; downgrades bare inline variable subscripts to `info`), `ZERO_OMML_EQUATIONS` blocking gate, `SHADED_TABLE_HEADER` warning, `LOCAL_PATH_LEAK` / `PROCESS_WORD_LEAK` checks, and PDF `BLANK_PAGE` detection in `structure_audit()`.
- **Documentation, Packaging & Regression Suite**:
  - Trimmed `SKILL.md` to <= 160 lines with explicit scenario routing and offloaded detailed schemas/contracts into `references/qa-gates.md`.
  - Expanded `references/drafting-patterns.md` with steel truss & RC main beam completeness baselines, `WAIVED_BY_USER` phased delivery, legacy/tracing/composite-sheet workflows, symmetry terminology red line, and rebar total-length decimal consistency.
  - Added upper version bounds to `requirements.txt`, froze verified reference versions in `requirements-tested.txt`, and added a comprehensive `tests/` pytest regression suite.

### Changed
- Split `cad_bridge.py inspect` verdict semantics into `drawing_clean`, `structure_clean`, `all_clean`, `audit_grade` (`FULL_PASS` / `PARTIAL_PASS_WITH_BLIND_SPOTS` / `FAIL`), `verified_complete`, and `checked_scope`; hard defects now strictly set `all_clean = False` and `audit_grade = "FAIL"`.
- Tightened compatibility claims in `SKILL.md`, `package.json`, `README.md`, and `README.en.md` to hardware-verified versions (`AutoCAD 2018 / 2025` tested; `Revit 2016` end-to-end & `2020` offline compile verified).

### Backward Compatibility
- All existing v4.0.0 CLI subcommands (`new-gb`, `inspect`, `batch-inspect`, `crop`, `verify-review`, `convert`, `plot-pdf`, `render`) and helper functions remain backward compatible. Legacy manifests without `image_sha256` continue to pass `verify-review` with an explicit `legacy_no_hash` warning.

## [4.0.0] - 2026-12-29

### Highlights
- Unbundled deterministic toolbox architecture with unified multimodal visual QA gate (`visual_review_manifest.json`) shared across CAD crops and PDF table samples.
- Added `scripts/steel_truss_helper.py`, `scripts/excel_template_guard.py`, `scripts/doc_table_qa.py`, and `references/drafting-patterns.md`.
- Upgraded `cad_bridge.py` (`MIDDLE_LEFT` title blocks, `TEXT vs CIRCLE` collision detection, `STRtree` spatial indexing, `engineering_lint`, `batch-inspect`, `crop`, `verify-review`), `cad_layout_helper.py` (foreground occlusion clipping & `_fit_h()`), and `gb50010_helper.py` (T-beams, crossing `h0` drop, hangers, crack width/deflection, envelope assertions).
