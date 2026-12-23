from app.resume_editor import Change, Suggestions, apply_changes


def test_draft_preserves_untouched_text_and_rejects_unsafe_edits():
    source = "Name\nBuilt 3 apps in Python.\nWrote SQL queries.\nWrote SQL queries.\nuser@example.org\n"
    changes = [
        ("Built 3 apps in Python.", "Developed 3 Python apps."),
        ("apps in Python.", "amazing applications."),
        ("Wrote SQL queries.", "Changed duplicate."),
        ("user@example.org", "other@example.org"),
        ("Not in the resume", "Invented experience"),
    ]
    result = apply_changes(source, Suggestions(changes=[Change(original=a, replacement=b) for a, b in changes]))
    assert result == {"original": source, "draft": source.replace(changes[0][0], changes[0][1]), "count": 1}


def test_no_edits_preserves_full_resume():
    source = "Built 2 websites." + "\n" * 13000 + "Education"
    change = Change(original="Built 2 websites.", replacement="Built 20 websites.")
    assert apply_changes(source, Suggestions(changes=[change]))["draft"] == source
