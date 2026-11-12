"""Deterministic presentation of validated findings and resolution records.

This gate checks presentation completeness, not the truth of reviewer evidence.
Technical Evidence Validation remains the reviewer's responsibility.
"""

import re

from jsonschema import Draft202012Validator

from uer_state.validation import SCHEMA, SENSITIVE


COMMENT_VALIDATOR = Draft202012Validator(SCHEMA["$defs"]["finding_comment"])
PLACEHOLDER = re.compile(r"^(?:potential issue here|please fix this|consider improving accessibility|"
                         r"todo|tbd|n/?a|unknown|неизвестно)[.!\s]*$", re.IGNORECASE)
CYRILLIC = re.compile(r"[А-Яа-яЁё]")
CODE = re.compile(r"`[^`]*`")


class CommentQualityError(ValueError):
    pass


def comment_language(project_id: int, configured: str | None = None) -> str:
    language = configured if configured is not None else ("ru" if project_id == 388 else "en")
    if language not in {"ru", "en"}:
        raise CommentQualityError("unsupported comment language")
    return language


def _safe(body: str) -> str:
    if not body.strip() or len(body) > 4096 or SENSITIVE.search(body) or "<!-- UER-" in body:
        raise CommentQualityError("comment is empty, unsafe, or too long")
    return body


def _unique(values) -> list[str]:
    return list(dict.fromkeys(value.strip() for value in values if value.strip()))


def _bullets(values) -> str:
    return "\n".join("- " + value.replace("\n", "\n  ") for value in _unique(values))


def render_finding(finding: dict, language: str) -> str:
    comment = finding.get("comment")
    if (not isinstance(comment, dict) or not COMMENT_VALIDATOR.is_valid(comment) or
            comment["language"] != language):
        raise CommentQualityError("validated structured comment in the selected language is required")
    if finding["evidence_level"] != "verified" or not finding["evidence_refs"]:
        raise CommentQualityError("verified finding evidence is required")
    prose = [comment[key] for key in ("title", "problem", "condition", "actual", "expected", "impact", "change")]
    prose += comment["constraints"] + comment["acceptance_criteria"] + comment["limitations"]
    if any(not text.strip() or PLACEHOLDER.fullmatch(text.strip()) for text in prose):
        raise CommentQualityError("comment has empty or generic content")
    # A bounded sanity check, not a language detector: identifiers in backticks
    # are exempt. Semantic quality, severity and causal claims need reviewer validation.
    for text in prose:
        narrative = CODE.sub("", text)
        if ((language == "ru" and re.search(r"[A-Za-zА-Яа-яЁё]", narrative) and not CYRILLIC.search(narrative)) or
                (language == "en" and CYRILLIC.search(narrative))):
            raise CommentQualityError("comment prose disagrees with selected language")
    if not CYRILLIC.search(" ".join(prose)) and language == "ru":
        raise CommentQualityError("Russian narrative is required")
    core = [comment[key].strip().casefold() for key in ("problem", "actual", "expected", "impact", "change")]
    if len(set(core)) != len(core):
        raise CommentQualityError("duplicate comment sections")
    ru = language == "ru"
    location = finding["location"]
    where = location.get("file", location.get("other", ""))
    if location.get("line") is not None:
        where += ":" + str(location["line"])
    if location.get("symbol"):
        where += " · " + location["symbol"]
    change_label = (("Обязательное исправление" if ru else "Required change")
                    if finding["disposition"] == "Required Fix"
                    else ("Предлагаемое улучшение" if ru else "Suggested improvement"))
    evidence = list(finding["evidence_refs"])
    if finding["rule_id"]:
        evidence.append("Rule ID: `" + finding["rule_id"] + "`")
    # Finding-specific limits are validated with the finding. Whole-review
    # coverage belongs in the engineering report, not repeated on every defect.
    limits = _unique(comment["limitations"])
    sections = [
        f"### {finding['id']} · {comment['title']}",
        f"{finding['severity']} · {finding['disposition']} · Evidence: {finding['evidence_level']} · {comment['category']}",
        f"**{'Проблема' if ru else 'Problem'}** — `{where}`\n\n{comment['problem']} {comment['condition']}",
        f"**{'Фактически' if ru else 'Actual'}:** {comment['actual']}\n\n"
        f"**{'Ожидается' if ru else 'Expected'}:** {comment['expected']}",
        f"**{'Последствия' if ru else 'Impact'}:** {comment['impact']}",
        f"**{change_label}:** {comment['change']}" +
        ("\n\n" + _bullets(comment["constraints"]) if comment["constraints"] else ""),
        f"**{'Доказательства' if ru else 'Evidence'}**\n\n{_bullets(evidence)}",
        f"**{'Критерии приёмки / Re-Review' if ru else 'Acceptance criteria / Re-Review'}**\n\n"
        + _bullets(comment["acceptance_criteria"]),
    ]
    if limits:
        sections.append(f"**{'Ограничения проверки' if ru else 'Verification limits'}**\n\n" + _bullets(limits))
    return _safe("\n\n".join(sections))


def render_resolution(record: dict, language: str) -> str:
    ru = language == "ru"
    technical = record["technical"]
    labels = {"fixed_verified": ("Исправление подтверждено", "Fix verified"),
              "incorrect_finding": ("Замечание опровергнуто", "Finding disproved"),
              "accepted_architecture": ("Архитектурное решение подтверждено", "Architecture validated"),
              "defect_present": ("Дефект сохраняется", "Defect remains"),
              "inconclusive": ("Недостаточно доказательств", "Evidence incomplete")}
    result = technical["result"]
    requirements = technical.get("requirements_verified", [])
    requirements_text = (_bullets(requirements) if requirements else
                         ("Отдельные критерии в записи не перечислены; см. доказательства и проверки."
                          if ru else "Individual criteria were not recorded; see evidence and checks."))
    limits = _bullets(record["limitations"]) or (
        "Дополнительные ограничения в технической оценке не указаны; это не подтверждение полного CI или browser E2E."
        if ru else "No additional assessment limits recorded; this does not establish full CI or browser E2E.")
    sections = [
        f"### {record['finding_id']} · Re-Review",
        f"**{'Проверенный commit' if ru else 'Reviewed commit'}:** `{record['git_snapshot']['head_sha']}`",
        f"**{'Результат' if ru else 'Result'}:** {labels[result][0 if ru else 1]} (`{result}`).",
    ]
    if result == "defect_present" and (details := technical.get("remaining_details")):
        heading = "Что осталось исправить" if ru else "What still needs fixing"
        sections.append(f"**{heading}**\n\n{_bullets(details)}")
    sections.extend([
        f"**{'Проверенные требования' if ru else 'Verified requirements'}**\n\n{requirements_text}",
        f"**{'Проверки' if ru else 'Checks'}**\n\n{_bullets(technical['checks'])}",
        f"**{'Доказательства' if ru else 'Evidence'}**\n\n{_bullets(record['evidence_refs'])}",
        f"**{'Ограничения' if ru else 'Limitations'}:** {limits}",
        f"**{'Технический статус' if ru else 'Technical status'}:** `{result}`; "
        + ("предлагаемый статус Finding" if ru else "proposed Finding status")
        + f": `{record['proposed_status']}`.",
    ])
    return _safe("\n\n".join(sections)) + f"\n\n<!-- UER-RES/v1:{record['id']} -->"
