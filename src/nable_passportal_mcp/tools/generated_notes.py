"""Passportal settings read by tools/generated.py (hooks)."""
EFFECTS: dict = {}

PAGING_PARAMS = (("resultsPerPage", "pageNum"), ("limit", "page"))

# Only these two tools return a secret in plain text; every other tool withholds these fields.
PLAIN_SECRET_TOOLS = frozenset({"passportal_get_password_data", "passportal_generate_password"})

# The client sends a change once, does not follow redirects and reports 3xx/5xx/non-JSON answers as unknown.
WRITE_KWARGS = {"strict_write": True}
# An empty 200 confirms nothing; a real 204 comes back as {"no_content": True}.
EMPTY_WRITE_UNKNOWN = True

_WHAT = {
    "passportal_get_password_data": "the stored password value (decrypt=true) or the full password record including its secret fields. "
                                    "With decrypt=true Passportal marks the password as Viewed in its audit trail",
    "passportal_generate_password": "a new random password made with the organization rules. Nothing is stored or changed",
}


def describe(op):
    what = _WHAT.get(op["name"])
    if what:
        return "Returns a password / secret in plain text: " + what + "."
    return op["summary"]


EFFECTS.update({k: "The secret is shown only in this answer; it is not logged or kept by this server." for k in _WHAT})
EFFECTS.update({
    "passportal_create_password": "Creates a password record in the client; a repeated call creates a second record, so check before sending again.",
    "passportal_update_password": "Overwrites the fields sent on the password record; the previous values cannot be restored through this server.",
    "passportal_disable_password": "Disables the password record; it can be turned on again with passportal_activate_password.",
    "passportal_activate_password": "Re-activates a disabled password record.",
    "passportal_replace_document": "Replaces the document: properties not sent are removed and cannot be restored through this server.",
    "passportal_replace_documents": "Batch replace: properties not sent are removed on every listed document and cannot be restored through this server.",
    "passportal_create_documents": "Creates a batch of documents; a repeated call creates duplicates, so check before sending again.",
})
