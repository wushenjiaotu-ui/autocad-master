#!/usr/bin/env python3
"""checklist_guard.py — Delivery checklist & strict-blind visual review guard (v4.1).

Validates:
  1. deliverable_checklist.json: ensures every item is IMPLEMENTED (with real non-empty
     evidence_file, concrete evidence_detail, and scale_deviation_note if scales differ)
     or explicitly WAIVED_BY_USER (with substantive waiver_reason). PLANNED / MISSING
     always fail closed.
  2. visual_review_manifest.json: supports standard and --strict-blind validation,
     including SHA-256 image binding, concrete text_quotes / geometry_facts,
     batch-stamping anomaly detection (when total >= 4), and source_script freshness.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
from typing import Any

_ALLOWED_DELIVERED = "IMPLEMENTED"
_ALLOWED_WAIVED = "WAIVED_BY_USER"
_NOT_DELIVERED = {"PLANNED", "MISSING"}
_MIN_DETAIL_CHARS = 10

_BINARY_EXTS = {
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff",
    ".pdf", ".dwg", ".xlsx", ".xls", ".docx", ".doc", ".pptx", ".zip", ".tgz", ".gz",
}

_PERFUNCTORY_ASCII_RE = re.compile(
    r"(?<![A-Za-z])(?:done|ok|okay|pass|passed|yes|todo|tbd|n/?a)(?![A-Za-z])",
    re.IGNORECASE,
)
_PERFUNCTORY_ZH = (
    "已完成", "已经完成", "全部完成", "认真完成", "做好了", "搞定了", "弄好了",
    "见附件", "见截图", "同上", "其余同", "略", "无", "已做", "做了", "已完成并截图",
    "没问题", "无问题", "looks good", "all good",
)
_GENERIC_DONE_RE = re.compile(
    r"^(?:已经|已)?(?:全部|认真|都)*(?:完成|做好|处理|改好|弄好|查看|核对|确认)"
    r"(?:并)?(?:截图|保存|检查|核对|通过)*(?:了)?[。.!！]*$"
)
_SHORT_PERFUNCTORY = {
    "ok", "okay", "done", "pass", "passed", "yes", "todo", "tbd",
    "略", "无", "同上", "其余同", "见附件", "见截图", "已完成", "做好了", "没问题", "无问题",
}
_GENERIC_FACTS = {
    "ok", "pass", "passed", "looks good", "all good", "no issues", "clean",
    "没问题", "无问题", "正常", "通过", "好看", "清晰", "整齐", "已查看",
}


def _is_perfunctory(text: Any) -> bool:
    """True when text is a bare placeholder / perfunctory phrase."""
    s = str(text or "").strip()
    if not s:
        return False
    low = s.lower()
    compact = re.sub(r"\s+", "", s)
    if _PERFUNCTORY_ASCII_RE.fullmatch(s) or low in {"n/a", "na"}:
        return True
    if len(compact) < _MIN_DETAIL_CHARS:
        return low in _SHORT_PERFUNCTORY or s in _SHORT_PERFUNCTORY
    if s in _PERFUNCTORY_ZH or low in _PERFUNCTORY_ZH:
        return True
    if _GENERIC_DONE_RE.fullmatch(s):
        return True
    if low in {"done", "ok", "okay", "pass", "passed", "yes", "todo", "tbd"}:
        return True
    return False


def _is_substantive(text: Any, min_chars: int = _MIN_DETAIL_CHARS) -> bool:
    """True when text is a concrete description rather than a placeholder."""
    s = str(text or "").strip()
    compact = re.sub(r"\s+", "", s)
    if len(compact) < min_chars:
        return False
    if _is_perfunctory(s):
        return False
    return True


def _norm_scale(value: Any) -> str:
    return str(value or "").strip().replace("：", ":").replace(" ", "").upper()


def _is_file_empty(path: Path, content: bytes) -> bool:
    """Binary files are empty iff 0 bytes; text files are empty if whitespace-only."""
    if len(content) == 0:
        return True
    if path.suffix.lower() in _BINARY_EXTS:
        return False
    # Also treat files with null bytes as binary.
    if b"\x00" in content[:4096]:
        return False
    return len(content.decode("utf-8", errors="ignore").strip()) == 0


def _empty_result(code: str, message: str, sha256: str | None = None) -> dict[str, Any]:
    return {
        "ok": False,
        "total_items": 0,
        "status_counts": {},
        "sheet_counts": {},
        "errors": [{"id": "checklist", "index": None, "code": code, "message": message, "severity": "error"}],
        "warnings": [],
        "sha256": sha256,
    }


def check_checklist(path: str | Path) -> dict[str, Any]:
    """Validate a v4.1 delivery checklist. Never raises on malformed user input."""
    p = Path(path)
    if not p.is_file():
        return _empty_result("CHECKLIST_NOT_FOUND", f"checklist not found: {p}")
    try:
        raw = p.read_bytes()
    except OSError as exc:
        return _empty_result("CHECKLIST_UNREADABLE", f"cannot read checklist: {exc}")
    digest = hashlib.sha256(raw).hexdigest()
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return _empty_result("CHECKLIST_UNREADABLE", f"invalid JSON: {exc}", digest)

    items = data.get("items") if isinstance(data, dict) else data
    if not isinstance(items, list) or len(items) == 0:
        return _empty_result("EMPTY_CHECKLIST", "checklist has no items", digest)

    base = p.resolve().parent
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    counts: Counter[str] = Counter()
    sheet_counts: Counter[str] = Counter()

    def add_err(iid: str, idx: int, code: str, msg: str) -> None:
        errors.append({"id": iid, "index": idx, "code": code, "message": msg, "severity": "error"})

    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            add_err(f"item-{idx + 1}", idx, "INVALID_ITEM", "checklist entry must be an object")
            continue
        iid = str(item.get("id") or f"item-{idx + 1}")
        raw_status = str(item.get("status") or "").strip()
        status = raw_status.upper()
        counts[status or "(missing)"] += 1
        target_sheet = str(item.get("target_sheet") or "").strip()
        if target_sheet:
            sheet_counts[target_sheet] += 1

        if status in _NOT_DELIVERED:
            add_err(iid, idx, "NOT_DELIVERED", f"status {status} is not a delivered item")
            continue
        if status == _ALLOWED_WAIVED:
            reason = item.get("waiver_reason")
            if not _is_substantive(reason) or _is_perfunctory(reason):
                add_err(
                    iid, idx, "WAIVER_REASON_TOO_SHORT",
                    "WAIVED_BY_USER requires a substantive waiver_reason (>= 10 non-space chars)",
                )
            continue
        if status != _ALLOWED_DELIVERED:
            add_err(
                iid, idx, "INVALID_STATUS",
                f"unsupported status '{raw_status}' (expected IMPLEMENTED or WAIVED_BY_USER)",
            )
            continue

        # IMPLEMENTED item: evidence_detail + evidence_file + scale deviation
        detail_text = str(item.get("evidence_detail") or "").strip()
        if _is_perfunctory(detail_text):
            add_err(
                iid, idx, "EVIDENCE_DETAIL_PERFUNCTORY",
                "evidence_detail is a bare placeholder (e.g. done/ok/已完成); describe concrete geometry/values",
            )
        elif not _is_substantive(detail_text):
            add_err(
                iid, idx, "EVIDENCE_DETAIL_TOO_SHORT",
                f"evidence_detail must be a concrete description of at least {_MIN_DETAIL_CHARS} non-space characters",
            )

        ev_file = item.get("evidence_file")
        if not ev_file or not str(ev_file).strip():
            add_err(iid, idx, "EVIDENCE_FILE_MISSING", "evidence_file is required and must point to a real file")
        else:
            ev_path = Path(str(ev_file))
            if not ev_path.is_absolute():
                ev_path = base / ev_path
            if not ev_path.is_file():
                add_err(iid, idx, "EVIDENCE_FILE_MISSING", f"evidence_file does not exist: {ev_path}")
            else:
                try:
                    content = ev_path.read_bytes()
                except OSError as exc:
                    add_err(iid, idx, "EVIDENCE_FILE_MISSING", f"evidence_file cannot be read: {exc}")
                else:
                    if _is_file_empty(ev_path, content):
                        add_err(
                            iid, idx, "EVIDENCE_FILE_EMPTY",
                            "evidence_file exists but is empty; delivered items require a non-empty artifact",
                        )

        req_s = _norm_scale(item.get("required_scale"))
        act_s = _norm_scale(item.get("actual_scale"))
        if req_s and act_s and req_s != act_s:
            note = item.get("scale_deviation_note")
            if not _is_substantive(note):
                add_err(
                    iid, idx, "SCALE_DEVIATION_NOTE_REQUIRED",
                    f"required_scale {req_s} differs from actual_scale {act_s}; scale_deviation_note must document approval",
                )

    return {
        "ok": len(errors) == 0,
        "total_items": len(items),
        "status_counts": dict(counts),
        "sheet_counts": dict(sheet_counts),
        "errors": errors,
        "warnings": warnings,
        "sha256": digest,
        "checklist": str(p.resolve()),
    }


def _tokenize_for_jaccard(text: str) -> set[str]:
    """Tokenize Chinese bigrams + ASCII words for copy-paste similarity checks."""
    s = re.sub(r"\s+", "", str(text or "").lower())
    if not s:
        return set()
    tokens: set[str] = set(re.findall(r"[a-z0-9_.\-]+", s))
    cjk = re.findall(r"[\u4e00-\u9fff]+", s)
    for seg in cjk:
        if len(seg) == 1:
            tokens.add(seg)
        else:
            for i in range(len(seg) - 1):
                tokens.add(seg[i : i + 2])
    return tokens


def _parse_iso_ts(val: Any) -> float | None:
    if not val:
        return None
    s = str(val).strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(s).timestamp()
    except Exception:
        return None


def verify_visual_manifest(
    manifest_path: str | Path,
    *,
    min_fact_chars: int = 15,
    strict_blind: bool = False,
) -> dict[str, Any]:
    """Validate visual_review_manifest.json with optional --strict-blind anti-whitewash gate."""
    p = Path(manifest_path).resolve()
    if not p.is_file():
        return {"ok": False, "error": f"Manifest file not found: {p}", "manifest": str(p)}
    try:
        data = json.loads(p.read_text(encoding="utf-8-sig"))
    except Exception as exc:
        return {"ok": False, "error": f"Manifest unreadable: {exc}", "manifest": str(p)}

    items = data.get("items", [])
    if not items:
        return {"ok": False, "error": "Manifest contains zero items.", "manifest": str(p)}

    counts: Counter[str] = Counter()
    failures: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    image_hash_checked = 0
    image_hash_mismatches = 0

    verified_timestamps: list[float] = []
    verified_fact_tokens: list[tuple[str, set[str]]] = []

    for idx, it in enumerate(items):
        status = str(it.get("status", "UNVERIFIED")).strip().upper()
        img = str(it.get("image", ""))
        name = str(it.get("name", f"item_{idx}"))
        counts[status] += 1

        img_path = Path(img) if img else None
        if img_path is not None and not img_path.is_absolute():
            img_path = p.parent / img_path
        if img_path is None or not img_path.is_file():
            failures.append({"name": name, "reason": "image_missing", "image": img})
            continue

        # SHA-256 binding
        recorded_sha = str(it.get("image_sha256") or "").strip().lower()
        if recorded_sha:
            try:
                actual_sha = hashlib.sha256(img_path.read_bytes()).hexdigest()
            except OSError as exc:
                failures.append({"name": name, "reason": "image_unreadable", "image": img, "error": str(exc)})
                continue
            image_hash_checked += 1
            if actual_sha != recorded_sha:
                image_hash_mismatches += 1
                failures.append({
                    "name": name,
                    "status": status,
                    "reason": "image_hash_mismatch",
                    "image": str(img_path),
                    "image_sha256": recorded_sha,
                    "actual_sha256": actual_sha,
                    "detail": "image_sha256 does not match the current image on disk (stale or replaced)",
                })
        else:
            warnings.append({
                "name": name,
                "code": "legacy_no_hash",
                "message": "legacy manifest item has no image_sha256; hash binding skipped",
            })

        # Optional source_script freshness check
        src_script = str(it.get("source_script") or "").strip()
        if src_script:
            sp = Path(src_script)
            if not sp.is_absolute():
                sp = p.parent / sp
            if sp.is_file():
                try:
                    if img_path.stat().st_mtime + 1.0 < sp.stat().st_mtime:
                        failures.append({
                            "name": name,
                            "status": status,
                            "reason": "STALE_EXPORT_OLDER_THAN_SCRIPT",
                            "source_script": str(sp),
                            "detail": "exported image mtime is older than source_script mtime; re-export and re-inspect",
                        })
                except OSError:
                    pass

        if status in ("VERIFIED_PASS", "VERIFIED_ISSUES"):
            facts = str(it.get("visible_facts", "")).strip()
            compact_facts = re.sub(r"\s+", "", facts)
            if len(compact_facts) < min_fact_chars or facts.lower() in _GENERIC_FACTS or _is_perfunctory(facts):
                failures.append({
                    "name": name,
                    "status": status,
                    "reason": f"visible_facts too short or generic (need >= {min_fact_chars} chars describing concrete geometry/text)",
                })

            ts = _parse_iso_ts(it.get("updated_at"))
            if ts is not None:
                verified_timestamps.append(ts)
            fact_blob = facts + " " + str(it.get("geometry_facts") or "")
            verified_fact_tokens.append((name, _tokenize_for_jaccard(fact_blob)))

            if strict_blind:
                quotes = it.get("text_quotes")
                valid_quotes = [str(q).strip() for q in quotes if str(q).strip()] if isinstance(quotes, list) else []
                if len(valid_quotes) < 2:
                    failures.append({
                        "name": name,
                        "status": status,
                        "reason": "STRICT_BLIND_TEXT_QUOTES_MISSING",
                        "detail": "strict-blind requires text_quotes with >= 2 verbatim strings copied from the image",
                    })
                geo_facts = str(it.get("geometry_facts") or "").strip()
                if len(re.sub(r"\s+", "", geo_facts)) < 20 or _is_perfunctory(geo_facts):
                    failures.append({
                        "name": name,
                        "status": status,
                        "reason": "STRICT_BLIND_GEOMETRY_FACTS_TOO_SHORT",
                        "detail": "strict-blind requires geometry_facts >= 20 non-space chars of observed layout/geometry",
                    })
                role = str(it.get("reviewer_role") or "").strip().lower()
                if not role or role in ("self", "author", "same_session"):
                    warnings.append({
                        "name": name,
                        "code": "SELF_REVIEW_WARNING",
                        "message": "reviewer_role is missing or self-review; prefer isolated independent review for critical sheets",
                    })

        elif status == "UNVERIFIED_NO_VISION":
            err = str(it.get("vision_error", "")).strip()
            if len(err) < 8:
                failures.append({
                    "name": name,
                    "status": status,
                    "reason": "UNVERIFIED_NO_VISION requires verbatim non-empty vision_error (>= 8 chars)",
                })
        else:
            failures.append({
                "name": name,
                "status": status,
                "reason": "Item is UNVERIFIED or has invalid status (must inspect or record genuine vision_error)",
            })

    # Anti-batch-stamping anomaly detection (only when total >= 4 to avoid false positives on small reviews)
    if strict_blind and len(items) >= 4:
        if len(verified_timestamps) >= 4:
            span = max(verified_timestamps) - min(verified_timestamps)
            if span <= 2.0:
                failures.append({
                    "name": "manifest",
                    "reason": "SUSPECT_BATCH_STAMPING",
                    "detail": f"all {len(verified_timestamps)} verified entries updated within {span:.2f}s (<= 2.0s); suspected scripted bulk stamping",
                })
        if len(verified_fact_tokens) >= 4:
            high_sim_pairs = 0
            total_pairs = 0
            for i in range(len(verified_fact_tokens)):
                _, ta = verified_fact_tokens[i]
                for j in range(i + 1, len(verified_fact_tokens)):
                    _, tb = verified_fact_tokens[j]
                    total_pairs += 1
                    union = ta | tb
                    sim = (len(ta & tb) / len(union)) if union else 1.0
                    if sim > 0.78:
                        high_sim_pairs += 1
            if total_pairs > 0 and (high_sim_pairs / total_pairs) > 0.50:
                failures.append({
                    "name": "manifest",
                    "reason": "SUSPECT_BATCH_STAMPING",
                    "detail": f"{high_sim_pairs}/{total_pairs} fact pairs have Jaccard similarity > 0.78; suspected copy-pasted review notes",
                })

    ok = len(failures) == 0 and counts.get("UNVERIFIED", 0) == 0
    return {
        "ok": ok,
        "strict_blind": strict_blind,
        "manifest": str(p),
        "total": len(items),
        "status_counts": dict(counts),
        "failures": failures,
        "warnings": warnings,
        "image_hash_checked": image_hash_checked,
        "image_hash_mismatches": image_hash_mismatches,
    }


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Validate v4.1 delivery checklist evidence/waiver/scale guard")
    ap.add_argument("checklist")
    args = ap.parse_args(argv)
    res = check_checklist(args.checklist)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
