"""The allow-listed text fields shared by the recorder and the local history."""

import json


def field(value, limit, *, optional=False):
    if (
        not isinstance(value, str)
        or len(value) > limit
        or not value.isprintable()
        or (not optional and not value.strip())
    ):
        raise ValueError("Missing or invalid profile field")
    return value.strip()


def profile(data):
    """Copy only displayable metadata. Never include a CV body, URL query or file path."""
    if not isinstance(data, dict) or data.get("mode") not in (
        "short",
        "longer",
        "real",
    ):
        raise ValueError("Choose short, longer or real")
    candidate = data["candidate"]
    vacancy = data["vacancy"]
    if not isinstance(candidate, dict) or not isinstance(vacancy, dict):
        raise TypeError("Candidate and vacancy must be objects")
    if candidate["fictional"] is not (data["mode"] == "short") or vacancy[
        "fictional"
    ] is not (data["mode"] != "real"):
        raise ValueError("Candidate or vacancy does not match this mode")
    filename = field(candidate["filename"], 180)
    if "/" in filename or chr(92) in filename or filename in (".", ".."):
        raise ValueError("Pass the résumé filename only")
    roles = candidate["experience"]
    contacts = candidate["contacts"]
    if (
        not isinstance(roles, list)
        or len(roles) > 60
        or not isinstance(contacts, list)
        or len(contacts) > 10
    ):
        raise ValueError("Provide experience and contact lists")
    job = {
        "title": field(vacancy["title"], 100),
        "company": field(vacancy["company"], 100, optional=True),
        "summary": field(vacancy["summary"], 180),
        "fictional": vacancy["fictional"],
    }
    info = {
        "fictional": candidate["fictional"],
        "filename": filename,
        "name": field(candidate["name"], 100),
        "title": field(candidate["title"], 120, optional=True),
        "contacts": [field(contact, 160) for contact in contacts],
        "experience": [
            {
                k: field(
                    item[k],
                    110 if k in ("title", "company") else 32,
                    optional=k != "title",
                )
                for k in ("company", "title", "start", "end")
            }
            for item in roles
        ],
    }
    out = {"mode": data["mode"], "candidate": info, "vacancy": job}
    if data["mode"] == "short":
        tag = field(data["question_id"], 3)
        if (
            not tag.isascii()
            or not tag.isdecimal()
            or len(tag) != 3
            or not 1 <= int(tag) <= 100
        ):
            raise ValueError("Invalid question number")
        out["question_id"] = tag
    if len(json.dumps(out, ensure_ascii=False).encode()) > 32000:
        raise ValueError("Profile too long")
    return out
