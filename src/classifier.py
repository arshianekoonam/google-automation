"""Rule-based & heuristic classifier for academic and immigration emails."""

from __future__ import annotations

import re
from typing import Iterable, Tuple

from .config import (
    ACADEMIC_KEYWORDS,
    CRITICAL_PHRASES,
    NOISE_INDICATORS,
    WATCHED_DOMAINS,
)
from .models import ClassificationResult, CustomRule, EmailMessage, Priority

_GENERIC_ACADEMIC_SUFFIXES: Tuple[str, ...] = (".edu", ".ac.")
_EUROPEAN_CCTLDS: Tuple[str, ...] = (".fi", ".no", ".it", ".se", ".dk", ".de")


def _domain_matches(sender_domain: str, target_domain: str) -> bool:
    """Return True if sender_domain equals target_domain or is a subdomain of it."""
    if not sender_domain or not target_domain:
        return False
    return sender_domain == target_domain or sender_domain.endswith("." + target_domain)


def _contains_phrase(haystack: str, phrase: str) -> bool:
    """Match a phrase with word boundaries so short tokens avoid false substrings."""
    pattern = r"\b" + re.escape(phrase.lower()) + r"\b"
    return re.search(pattern, haystack) is not None


def _guess_country_tag(domain: str, haystack: str) -> str:
    """Infer a concise country/region badge when not matched via exact WATCHED_DOMAINS."""
    if domain.endswith(".fi") or "finland" in haystack or "migri" in haystack or "opintopolku" in haystack:
        return "FI Finland"
    if domain.endswith(".no") or "norway" in haystack or "udi" in haystack or "soknadsweb" in haystack:
        return "NO Norway"
    if domain.endswith(".it") or "italy" in haystack or "universitaly" in haystack or "dsu" in haystack:
        return "IT Italy"
    if domain.endswith(".se") or "sweden" in haystack or "migrationsverket" in haystack:
        return "SE Sweden"
    if domain.endswith(".dk") or "denmark" in haystack:
        return "DK Denmark"
    if domain.endswith(".de") or "germany" in haystack or "daad" in haystack:
        return "DE Germany"
    return "Global / Academic"


class EmailClassifier:
    """Scores incoming emails for university admission, visa, and exam importance."""

    def __init__(self, min_notify_priority: Priority = Priority.NORMAL) -> None:
        self.min_notify_priority = min_notify_priority

    def classify(
        self,
        email: EmailMessage,
        custom_rules: Iterable[CustomRule] = (),
    ) -> ClassificationResult:
        """Analyze headers and body to produce a ClassificationResult."""
        rules_list = list(custom_rules)
        domain = email.sender_domain
        sender_email_low = email.sender_email.strip().lower()
        haystack = "\n".join(
            part for part in (email.sender_name, email.subject, email.snippet, email.body_text[:4000]) if part
        ).lower()

        # 1. Explicit user ignore rules always short-circuit
        for rule in rules_list:
            if rule.rule_type == "ignore":
                pat = rule.pattern.strip().lower()
                if pat and (pat in sender_email_low or pat in haystack or _domain_matches(domain, pat)):
                    return ClassificationResult(
                        priority=Priority.IGNORE,
                        score=0,
                        category="Ignored",
                        country_tag="-",
                        matched_rules=(f"ignore:{rule.pattern}",),
                        should_notify=False,
                    )

        score = 0
        category = "General Academic"
        country_tag = ""
        matched_rules: list[str] = []
        action_hints: list[str] = []

        # 2. Custom user watch rules (highest trust)
        for rule in rules_list:
            pat = rule.pattern.strip().lower()
            if not pat:
                continue
            if rule.rule_type == "domain":
                if "@" in pat and sender_email_low == pat:
                    score += 75
                    matched_rules.append(f"custom_sender:{pat}")
                elif _domain_matches(domain, pat):
                    score += 70
                    matched_rules.append(f"custom_domain:{pat}")
            elif rule.rule_type == "keyword" and _contains_phrase(haystack, pat):
                score += 55
                matched_rules.append(f"custom_kw:{pat}")

        # 3. Curated immigration & university domains
        for watched_dom, (weight, dom_cat, dom_country) in WATCHED_DOMAINS.items():
            if _domain_matches(domain, watched_dom):
                score += weight
                category = dom_cat
                country_tag = dom_country
                matched_rules.append(f"domain:{watched_dom}")
                break

        # 4. Generic academic domains (.edu / .ac.*) if not matched above
        if not matched_rules and domain:
            if any(domain.endswith(suf) or suf in domain for suf in _GENERIC_ACADEMIC_SUFFIXES):
                score += 42
                category = "University / Research"
                matched_rules.append("suffix:academic")
            elif any(domain.endswith(cc) for cc in _EUROPEAN_CCTLDS):
                # Moderate baseline only; still needs an academic/visa keyword to cross threshold
                score += 18
                matched_rules.append("suffix:eu_region")

        # 5. High-urgency decision / immigration / action phrases
        has_critical_phrase = False
        for phrase, (weight, hint) in CRITICAL_PHRASES.items():
            if _contains_phrase(haystack, phrase):
                score += weight
                has_critical_phrase = True
                matched_rules.append(f"phrase:{phrase}")
                if hint not in action_hints:
                    action_hints.append(hint)
                if category == "General Academic" and "visa" in phrase or "permit" in phrase:
                    category = "Immigration / Visa"

        # 6. Standard academic/application keywords (cap total keyword contribution to avoid inflation)
        kw_score = 0
        for kw, weight in ACADEMIC_KEYWORDS.items():
            if _contains_phrase(haystack, kw):
                kw_score += weight
                matched_rules.append(f"kw:{kw}")
        score += min(kw_score, 75)

        # 7. Anti-noise suppression for newsletters & promotional blasts
        is_promo_labeled = "CATEGORY_PROMOTIONS" in email.labels
        has_noise = any(noise in haystack for noise in NOISE_INDICATORS)
        if not has_critical_phrase and (has_noise or is_promo_labeled):
            score -= 50
            matched_rules.append("penalty:promo_noise")

        score = max(0, score)
        if not country_tag:
            country_tag = _guess_country_tag(domain, haystack)

        if score >= 90:
            priority = Priority.CRITICAL
        elif score >= 60:
            priority = Priority.HIGH
        elif score >= 40:
            priority = Priority.NORMAL
        else:
            priority = Priority.IGNORE

        should_notify = (
            priority != Priority.IGNORE and priority.rank >= self.min_notify_priority.rank
        )
        return ClassificationResult(
            priority=priority,
            score=score,
            category=category,
            country_tag=country_tag,
            matched_rules=tuple(matched_rules[:10]),
            action_hints=tuple(action_hints[:5]),
            should_notify=should_notify,
        )
