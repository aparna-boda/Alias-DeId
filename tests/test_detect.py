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


def address_spans(text):
    spans = resolve_overlaps(RegexDetector().detect(text))
    return [text[s.start : s.end] for s in spans if s.kind == "ADDRESS"]


def test_us_street_address_with_city_state_zip():
    # BR-08: street addresses are detected, including city, state and ZIP
    assert address_spans("Send it to 742 Evergreen Terrace, Springfield, IL 62704 today.") == [
        "742 Evergreen Terrace, Springfield, IL 62704"
    ]
    assert address_spans("Ship to 55 W. 46th St., Suite 1200, New York, NY 10036-4105.") == [
        "55 W. 46th St., Suite 1200, New York, NY 10036-4105"
    ]


def test_other_address_formats():
    assert address_spans("Office: 12 High Street, London SW1A 1AA.") == [
        "12 High Street, London SW1A 1AA"
    ]
    assert address_spans("Mail: PO Box 4417, Austin, TX 78701") == ["PO Box 4417, Austin, TX 78701"]
    assert address_spans("Kontakt: Hauptstraße 12, 10115 Berlin") == [
        "Hauptstraße 12, 10115 Berlin"
    ]
    assert address_spans("Moved to 88 Cedar Lane, Denver.") == ["88 Cedar Lane, Denver"]
    assert address_spans("At 48213 Johnson Shoals, Apt. 412, Lake Jennifer, MO 64082.") == [
        "48213 Johnson Shoals, Apt. 412, Lake Jennifer, MO 64082"
    ]
    assert address_spans("HQ: 77 Bay Vista, Toronto, ON, M5V 2T6") == [
        "77 Bay Vista, Toronto, ON, M5V 2T6"
    ]
    assert address_spans("Office: 123 Maple Crossroad, 75008, Paris") == [
        "123 Maple Crossroad, 75008, Paris"
    ]
    assert address_spans("BORROWER AT 12 OAK RIDGE RD") == ["12 OAK RIDGE RD"]


def test_address_look_alikes_not_matched():
    for text in (
        "a 3 Way split of the fee",
        "within 10 Business Days of notice",
        "Section 3 Court rules apply",
        "We sold 300 Main shares",
        "Page 4 Key points",
        "we will rest 2 days",
        "On XX/XX/XXXX I paid {$500.00} at XXXX XXXX",
    ):
        assert address_spans(text) == [], text


def test_address_outranks_phone_on_overlap():
    # A ZIP+4 must not be split off as a phone number
    text = "1 Elm St, Dover, DE 19901-1234"
    spans = resolve_overlaps(RegexDetector().detect(text))
    assert [s.kind for s in spans] == ["ADDRESS"]


def test_scrub_masks_address(masker):
    out, counts = scrub_text("Deliver to 9 Pine Road, Fresno, CA 93721.", masker)
    assert "[ADDRESS:al1.k1." in out
    assert "Pine Road" not in out and "93721" not in out
    assert counts == {"ADDRESS": 1}


def person_spans(text):
    spans = resolve_overlaps(RegexDetector().detect(text))
    return [text[s.start : s.end] for s in spans if s.kind == "PERSON"]


def test_names_after_cue_words():
    # BR-08: names in letters and forms are found by their cue words
    assert person_spans("Dear Mr. John A. Smith,\nThank you.") == ["Mr. John A. Smith"]
    assert person_spans("Sincerely,\nPriya Nguyen\nSenior Analyst") == ["Priya Nguyen"]
    assert person_spans("Borrower: James O'Neil Jr.") == ["James O'Neil Jr."]
    assert person_spans("Signed by McKenzie Brown on 3/4") == ["McKenzie Brown"]


def test_cue_words_without_a_person_are_ignored():
    for text in ("Dear Customer,", "To: The Board", "From: Acme Bank", "Dear Valued Client,"):
        assert person_spans(text) == [], text


def test_expand_name_adds_title_initials_and_suffix():
    from alias_deid.detect import expand_name

    text = "Our client Mr. John A. Smith Jr. paid."
    i = text.index("John")
    assert text[slice(*expand_name(text, i, i + 4))] == "Mr. John A. Smith Jr."
    text = "We paid Mary Ann Smith in full."
    i = text.index("Ann")
    assert text[slice(*expand_name(text, i, i + 9))] == "Mary Ann Smith"
    text = "Yesterday Ann Smith called."  # sentence start: do not widen left
    i = text.index("Ann")
    assert text[slice(*expand_name(text, i, i + 9))] == "Ann Smith"
    text = "Payment from John at Acme Bank"
    i = text.index("John")
    assert text[slice(*expand_name(text, i, i + 4))] == "John"


def test_scrub_masks_person(masker):
    out, counts = scrub_text("Dear Leah Kim, your card is ready.", masker)
    assert "[PERSON:al1.k1." in out and "Leah" not in out
    assert counts == {"PERSON": 1}


def test_middle_initial_names():
    assert person_spans("Wire approved for John A. Smith today") == ["John A. Smith"]
    assert person_spans("BENEFICIARY JOHN A. SMITH") == ["JOHN A. SMITH"]
    assert person_spans("See Section A. Bank rules") == []


def test_known_given_name_followed_by_surname():
    assert person_spans("The account of Leah Kim was closed.") == ["Leah Kim"]
    assert person_spans("PRIYA NGUYEN signed the form") == ["PRIYA NGUYEN"]
    assert person_spans("Contact Diego Fernandez-Lopez today") == ["Diego Fernandez-Lopez"]
    # Not names: street, state code, company, common-word "given names" left out of the list
    for text in ("Meet at Victoria Street", "Austin TX 78701 office", "a Grace Period applies"):
        assert person_spans(text) == [], text
