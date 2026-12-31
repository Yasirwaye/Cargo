"""What a PC remembers after the server accepts its enrolment code."""


def save_enrolment(db, answer: dict) -> None:
    for key, value in (("tenant_id", answer["tenant"]["id"]), ("tenant_name", answer["tenant"]["name"]), ("reference_prefix", answer["tenant"]["reference_prefix"]),
                       ("branch_id", answer["branch"]["id"]), ("branch_code", answer["branch"]["code"]), ("branch_name", answer["branch"]["name"]),
                       ("licence_public_key", answer.get("licence_public_key", "")), ("support_phone", answer.get("support_phone", ""))):
        db.set_setting(key, value)   # the licence key is trusted from here on: it arrived over HTTPS at the moment of enrolment
