"""Structure-aware detection. All values are invented."""

from alias_deid.detect import RegexDetector, resolve_overlaps


def found(text, kinds=("PERSON", "ADDRESS")):
    spans = resolve_overlaps(RegexDetector().detect(text))
    return [(s.kind, text[s.start : s.end]) for s in spans if s.kind in kinds]


def test_csv_columns_by_header():
    # BR-08: names and addresses in CSV cells are found from the column header
    text = (
        "transaction_id,customer_name,amount,billing_address\n"
        '"T1","Leah Kim","120.00","12 Oak Rd, Austin, TX 78701"\n'
        "T2,Omar Haddad,55.10,PO Box 12"
    )
    assert found(text) == [
        ("PERSON", "Leah Kim"),
        ("ADDRESS", "12 Oak Rd, Austin, TX 78701"),
        ("PERSON", "Omar Haddad"),
        ("ADDRESS", "PO Box 12"),
    ]


def test_csv_without_person_columns_is_left_alone():
    text = "product,amount,currency\nGold Plan,120.00,USD\nSilver Plan,55.10,USD"
    assert found(text) == []


def test_xml_and_json_fields():
    xml = "<party><partyName>Grace Ito</partyName><bankName>First Prairie</bankName></party>"
    assert found(xml) == [("PERSON", "Grace Ito")]
    js = '{"name": "Diego Brown", "company_name": "Acme LLC", "user_name": "dbrown"}'
    assert found(js) == [("PERSON", "Diego Brown")]


def test_label_value_lines():
    text = "Policyholder: Ruth Patel\nProduct Name: Gold Plan\nAddress: 9 Elm St\nStatus: Active"
    assert found(text) == [("PERSON", "Ruth Patel"), ("ADDRESS", "9 Elm St")]


def test_edi_segments():
    text = "ISA*00~N1*BT*Chen Smith~N3*45 Cedar Ln~NM1*IL*1*Okafor*James*A~"
    assert found(text) == [
        ("PERSON", "Chen Smith"),
        ("ADDRESS", "45 Cedar Ln"),
        ("PERSON", "Okafor*James*A"),
    ]


def test_swift_party_fields():
    text = ":20:REF123\n:50K:/12345678\nMARIA ALVAREZ\n12 HIGH STREET LONDON\n:71A:SHA"
    assert found(text) == [("PERSON", "MARIA ALVAREZ"), ("ADDRESS", "12 HIGH STREET LONDON")]


def test_edi_contact_segment():
    assert found("PER*IC*Leah Kim*TE*5550001111~") == [("PERSON", "Leah Kim")]


def test_fix_name_values_only_in_fix_messages():
    msg = "8=FIX.4.4|35=D|448=Grace Ito|55=AAPL|58=Ordered by Omar Haddad|"
    assert found(msg) == [("PERSON", "Grace Ito")]
    # Same shape outside a FIX message is left to the other detectors
    assert found("Ref|12=Gold Plan|") == []


def test_canadian_address_without_spaces():
    text = "Ship: 123 Maple Street,Toronto,ON,M5V2T6,CA"
    assert found(text, kinds=("ADDRESS",)) == [("ADDRESS", "123 Maple Street,Toronto,ON,M5V2T6")]
