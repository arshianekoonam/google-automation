"""Unit tests for academic & immigration email classifier."""

from src.classifier import EmailClassifier
from src.models import CustomRule, EmailMessage, Priority


def _make_email(
    sender_email: str,
    subject: str,
    snippet: str = "",
    body_text: str = "",
    sender_name: str = "",
    labels: tuple[str, ...] = (),
) -> EmailMessage:
    return EmailMessage(
        message_id="<test-id@example.com>",
        sender_name=sender_name,
        sender_email=sender_email,
        subject=subject,
        snippet=snippet,
        body_text=body_text,
        labels=labels,
    )


def test_migri_additional_info_is_critical():
    clf = EmailClassifier()
    msg = _make_email(
        sender_email="noreply@migri.fi",
        sender_name="Migri",
        subject="Request for further information on your residence permit",
        snippet="Please log in to Enter Finland before deadline.",
    )
    res = clf.classify(msg)
    assert res.priority == Priority.CRITICAL
    assert res.should_notify is True
    assert "FI Finland" == res.country_tag
    assert "Immigration / Visa" == res.category
    assert "Additional Docs Requested" in res.action_hints


def test_udi_norway_and_polimi_high_or_critical():
    clf = EmailClassifier()
    udi = _make_email(
        sender_email="no-reply@udi.no",
        subject="Your case has an update",
        snippet="Check UDI portal for status update.",
    )
    polimi = _make_email(
        sender_email="admissions@polimi.it",
        subject="Conditional Offer for MSc Computer Science",
        snippet="Congratulations, you have been admitted to Politecnico di Milano.",
    )
    res_udi = clf.classify(udi)
    res_polimi = clf.classify(polimi)

    assert res_udi.priority in (Priority.HIGH, Priority.CRITICAL)
    assert res_udi.country_tag == "NO Norway"
    assert res_polimi.priority == Priority.CRITICAL
    assert res_polimi.country_tag == "IT Italy"


def test_promotional_university_webinar_is_suppressed():
    clf = EmailClassifier()
    promo = _make_email(
        sender_email="events@aalto.fi",
        subject="Join our Virtual Fair & Open Day Webinar!",
        snippet="Register now for our student ambassador chat and top universities ranked newsletter.",
        labels=("CATEGORY_PROMOTIONS",),
    )
    res = clf.classify(promo)
    assert res.priority == Priority.IGNORE
    assert res.should_notify is False


def test_commercial_country_domain_is_ignored():
    clf = EmailClassifier()
    shop = _make_email(
        sender_email="orders@pizzashop.it",
        subject="Your weekend discount coupon!",
        snippet="Save 20% on pizza orders today.",
    )
    res = clf.classify(shop)
    assert res.priority == Priority.IGNORE
    assert res.should_notify is False


def test_custom_domain_and_ignore_rules():
    clf = EmailClassifier()
    custom_rules = [
        CustomRule(id=1, rule_type="domain", pattern="tu-berlin.de"),
        CustomRule(id=2, rule_type="ignore", pattern="newsletter@tu-berlin.de"),
    ]
    prof_mail = _make_email(
        sender_email="prof.mueller@tu-berlin.de",
        subject="Re: Master thesis supervision",
    )
    ignored_mail = _make_email(
        sender_email="newsletter@tu-berlin.de",
        subject="Monthly campus digest",
    )

    assert clf.classify(prof_mail, custom_rules).priority in (Priority.HIGH, Priority.CRITICAL)
    assert clf.classify(ignored_mail, custom_rules).priority == Priority.IGNORE


def test_min_notify_priority_filter():
    clf = EmailClassifier(min_notify_priority=Priority.HIGH)
    generic_edu = _make_email(
        sender_email="info@someuniversity.edu",
        subject="Library schedule update",
    )
    res = clf.classify(generic_edu)
    assert res.priority == Priority.NORMAL
    assert res.should_notify is False
