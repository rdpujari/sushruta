"""Lab values the Hospital Controller returned during a run are not published.

The robot speaks them through two f-strings in sushruta_hcc/missions.py (about lines 236 and 528):
  'Analysis finished: cTnT {..:.1f} ng/L, cTnI {..:.1f} ng/L, CK-MB {..:.1f} %. ' + verdict
  'Laboratory result: cTnT {..:.1f} ng/L, cTnI {..:.1f} ng/L, CK-MB {..:.1f} %.'
Redaction is by that template, not by value: each number becomes [withheld], the rest stays verbatim.
A redacted line is flagged (fourth field 1) so the page can say it is edited, not a verbatim quote."""
import re

MARK = "[withheld]"
TEMPLATE = re.compile(r"(cTnT )-?\d+(?:\.\d+)?( ng/L, cTnI )-?\d+(?:\.\d+)?( ng/L, CK-MB )-?\d+(?:\.\d+)?( %)")
LEAK = re.compile(r"(?i)(cTn[TI]|CK-MB)\W{0,3}\d")


def redact(text):
    """Return (text, edited)."""
    out, n = TEMPLATE.subn(lambda m: m.group(1) + MARK + m.group(2) + MARK + m.group(3) + MARK + m.group(4), text)
    return out, n > 0


def leaks(text):
    return bool(LEAK.search(text))
