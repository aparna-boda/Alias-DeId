from alias_deid.detect import RegexDetector, luhn_ok, resolve_overlaps, scrub_text


def kinds(text):
    return [s.kind for s in resolve_overlaps(RegexDetector().detect(text))]


def test_email_phone_ssn():
    text = "Email me at jane.doe@example.com or call (555) 123-4567. SSN 123-45-6789."
    assert kinds(text) == ["EMAIL", "PHONE", "SSN"]


def test_card_needs_luhn():
    assert luhn_ok("4111111111111111")
    assert kinds("card 4111 1111 1111 1111 was charged") == ["CARD"]
    assert "CARD" not in kinds("card 4111 1111 1111 1112 was charged")


def test_account_number_after_keyword():
    assert kinds("my account number 004418827 was frozen") == ["ACCOUNT"]
    assert kinds("acct ending in 4417") == ["ACCOUNT"]


def test_cfpb_placeholders_ignored():
    text = "On XX/XX/XXXX I called XXXX XXXX about my loan of {$5000.00}."
    assert kinds(text) == []


def test_scrub_replaces_spans(masker):
    text = "Contact jane.doe@example.com about account 77881234."
    out, counts = scrub_text(text, masker)
    assert "jane.doe@example.com" not in out
    assert "77881234" not in out
    assert out.startswith("Contact [EMAIL:al1.k1.")
    assert counts == {"EMAIL": 1, "ACCOUNT": 1}


def test_scrub_is_deterministic(masker):
    a, _ = scrub_text("call 555-123-4567", masker)
    b, _ = scrub_text("call 555-123-4567", masker)
    assert a == b
